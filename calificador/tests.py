import io
import tempfile
import zipfile
from pathlib import Path
from unittest.mock import Mock, patch

import requests
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from .carpetas import MAX_CARPETA, nombre_carpeta
from .entregas import detectar_formato, leer_archivos, preparar_entrega
from .models import Calificacion, Curso, Estudiante
from .moodle import Entrega, ErrorMoodle, elegir_enlace
from .tareas import descargar_entregas, ejecutar_calificacion

DATOS = {
    "url": "https://aula.test/course/section.php?id=2",
    "usuario": "docente",
    "contrasena": " clave#1 ",
    "nombre_curso": "Programación",
    "seccion": 1,
    "actividad": "Deber 1: Uso de IFs",
    "instrucciones": "Usar condicionales.",
}


def crear_zip():
    memoria = io.BytesIO()
    with zipfile.ZipFile(memoria, "w") as z:
        z.writestr("src/main.py", "print('ñ')")
    return memoria.getvalue()


class EntregasTests(SimpleTestCase):
    def setUp(self):
        temporal = tempfile.TemporaryDirectory()
        self.addCleanup(temporal.cleanup)
        self.carpeta = Path(temporal.name)

    def guardar(self, nombre, contenido):
        ruta = self.carpeta / nombre
        ruta.write_bytes(contenido)
        return ruta

    def test_detecta_por_contenido(self):
        casos = {
            "a.cpp": (b"int main(){}", "texto"),
            "utf16.cpp": ("int a;".encode("utf-16"), "texto"),
            "e.zip": (crear_zip(), "zip"),
            "mal_nombrado.cpp": (crear_zip(), "zip"),
            "informe.docx": (crear_zip(), "otro"),
            "roto.zip": (b"abc", "otro"),
            "e.rar": (b"Rar!\x1a\x07\x01\x00", "otro"),
        }
        for nombre, (contenido, esperado) in casos.items():
            with self.subTest(nombre):
                self.assertEqual(detectar_formato(self.guardar(nombre, contenido)), esperado)

    def test_zip_se_descomprime(self):
        preparar_entrega(self.guardar("e.zip", crear_zip()))
        with override_settings(CARPETA_ENTREGAS=self.carpeta):
            [archivo] = leer_archivos(["src/main.py", "no_existe.py"])
        self.assertEqual(archivo["contenido"], "print('ñ')")
        self.assertFalse((self.carpeta / "e.zip").exists())

    def test_formato_no_soportado(self):
        with self.assertRaises(ErrorMoodle):
            preparar_entrega(self.guardar("e.pdf", b"%PDF-1.7"))


class ElegirEnlaceTests(SimpleTestCase):
    enlaces = [("Deber 1", "u1"), ("Deber 10", "u10"), ("Deber 10", "u10")]

    def test_prefiere_nombre_exacto(self):
        self.assertEqual(elegir_enlace(self.enlaces, " deber  1", "la tarea"), ("Deber 1", "u1"))

    def test_parcial_ambiguo_o_inexistente(self):
        for nombre in ("Deber", "Examen"):
            with self.subTest(nombre), self.assertRaises(ErrorMoodle):
                elegir_enlace(self.enlaces, nombre, "la tarea")


class CarpetasTests(SimpleTestCase):
    def test_nombres_validos_en_windows(self):
        self.assertEqual(nombre_carpeta("Deber 1: Uso de IFs?"), "Deber 1 Uso de IFs")
        self.assertEqual(nombre_carpeta("../.."), "sin nombre")
        self.assertEqual(nombre_carpeta("CON"), "_CON")

    def test_nombres_largos_no_chocan(self):
        a, b = nombre_carpeta("x" * 80 + "1"), nombre_carpeta("x" * 80 + "2")
        self.assertNotEqual(a, b)
        self.assertLessEqual(len(a), MAX_CARPETA)


class DescargaTests(TestCase):
    """Descarga de entregas con las respuestas de Moodle simuladas."""

    def setUp(self):
        temporal = tempfile.TemporaryDirectory()
        self.addCleanup(temporal.cleanup)
        self.raiz = Path(temporal.name)
        ajustes = override_settings(CARPETA_ENTREGAS=self.raiz)
        ajustes.enable()
        self.addCleanup(ajustes.disable)
        self.curso = Curso.objects.create(url="https://aula.test", moodle_id=2, nombre="Programación")
        self.contenidos = {}

    def get(self, url, timeout):
        if url not in self.contenidos:
            raise requests.ConnectionError
        return Mock(url=url, content=self.contenidos[url])

    def entrega(self, id, nombre, **archivos):
        urls = []
        for archivo, contenido in archivos.items():
            url = f"https://aula.test/pluginfile.php/1/assignsubmission_file/submission_files/{id}/{archivo.replace('_', '.')}"
            if contenido is not None:
                self.contenidos[url] = contenido
            urls.append(url)
        return Entrega(id, nombre, urls)

    def descargar(self, *entregas, actividad="Deber 1: Uso de IFs"):
        datos = {k: v for k, v in DATOS.items() if k not in ("usuario", "contrasena")}
        calificacion = Calificacion.objects.create(**{**datos, "actividad": actividad}, curso=self.curso)
        descargar_entregas(calificacion, Mock(get=self.get), entregas)
        return calificacion

    def en_disco(self):
        return sorted(r.relative_to(self.raiz).as_posix() for r in self.raiz.rglob("*") if r.is_file())

    def test_una_carpeta_por_estudiante(self):
        calificacion = self.descargar(
            self.entrega(3, "Ana Pérez", a_cpp=b"<script>x</script>", b_h=b"int b;"),
            self.entrega(4, "Ana Pérez", e_zip=crear_zip()),
        )
        base = "Programación/Sección 1/Deber 1 Uso de IFs"
        esperado = {
            3: [f"{base}/Ana Pérez/a.cpp", f"{base}/Ana Pérez/b.h"],
            4: [f"{base}/Ana Pérez (2)/src/main.py"],
        }
        self.assertEqual(dict(Estudiante.objects.values_list("moodle_id", "archivos")), esperado)
        self.assertEqual(self.en_disco(), sorted(esperado[3] + esperado[4]))

        respuesta = self.client.get(reverse("calificador:detalle", args=[calificacion.pk]))
        self.assertContains(respuesta, "Estudiante: Ana Pérez")
        self.assertContains(respuesta, "&lt;script&gt;x&lt;/script&gt;")
        self.assertNotContains(respuesta, "main.py")

    def test_anterior_y_siguiente(self):
        self.descargar(self.entrega(9, "Otra actividad", x_cpp=b"x"), actividad="Deber 2")
        calificacion = self.descargar(
            self.entrega(3, "Zoe", z_cpp=b"z"),
            self.entrega(4, "Álvaro", a_cpp=b"a"),
            self.entrega(5, "Luis", l_cpp=b"l"),
        )
        url = reverse("calificador:detalle", args=[calificacion.pk])
        recorrido = []
        contexto = self.client.get(url).context
        self.assertIsNone(contexto["anterior"])
        while True:
            recorrido.append((contexto["estudiante"].nombre, len(contexto["archivos"])))
            if not contexto["siguiente"]:
                break
            previo = contexto["estudiante"]
            contexto = self.client.get(url, {"estudiante": contexto["siguiente"].pk}).context
            self.assertEqual(contexto["anterior"], previo)
        self.assertEqual(recorrido, [("Álvaro", 1), ("Luis", 1), ("Zoe", 1)])

        ajeno = Estudiante.objects.get(moodle_id=9).pk
        for invalido in (ajeno, "abc"):
            self.assertEqual(self.client.get(url, {"estudiante": invalido}).status_code, 404)

    def test_repetir_sustituye_solo_esa_actividad(self):
        self.descargar(self.entrega(3, "Ana", viejo_cpp=b"1"))
        self.descargar(self.entrega(3, "Ana", otro_cpp=b"2"), actividad="Deber 2")
        self.descargar(self.entrega(3, "Ana", nuevo_cpp=b"3"))
        archivos = Estudiante.objects.get().archivos
        self.assertEqual({a.rsplit("/")[-1] for a in archivos}, {"otro.cpp", "nuevo.cpp"})
        self.assertEqual(sorted(archivos), self.en_disco())

    def test_un_fallo_no_detiene_al_resto_ni_borra_lo_anterior(self):
        self.descargar(self.entrega(3, "Ana", a_cpp=b"1"))
        calificacion = self.descargar(
            self.entrega(3, "Ana", caido_cpp=None),
            self.entrega(4, "Luis", informe_pdf=b"%PDF-1.7"),
        )
        self.assertEqual(calificacion.estado, "completada")
        self.assertIn("1 de 2", calificacion.mensaje)
        self.assertIn("Luis: El formato", calificacion.mensaje)
        self.assertEqual([a.rsplit("/")[-1] for a in self.en_disco()], ["a.cpp", "informe.pdf"])

    def test_si_fallan_todas_es_error(self):
        with self.assertRaises(ErrorMoodle):
            self.descargar(self.entrega(3, "Ana", caido_cpp=None))


class VistasTests(TestCase):
    @patch("calificador.views.iniciar_calificacion")
    def test_formulario_inicia_y_no_guarda_credenciales(self, iniciar):
        respuesta = self.client.post(reverse("calificador:nueva"), DATOS, follow=True)
        calificacion = Calificacion.objects.get()
        iniciar.assert_called_once_with(calificacion, "docente", " clave#1 ")
        self.assertEqual(calificacion.url, "https://aula.test")
        self.assertContains(respuesta, "La calificación ha comenzado")
        self.assertNotIn("clave#1", str(Calificacion.objects.values()))

    @patch("calificador.views.iniciar_calificacion")
    def test_formulario_incompleto(self, iniciar):
        respuesta = self.client.post(reverse("calificador:nueva"), {**DATOS, "nombre_curso": ""})
        self.assertEqual(respuesta.status_code, 200)
        self.assertNotContains(respuesta, "clave#1")
        iniciar.assert_not_called()

    @patch("calificador.tareas.connection")
    @patch("calificador.tareas.moodle.iniciar_sesion", side_effect=ErrorMoodle("Clave mala"))
    @patch("calificador.tareas.moodle.crear_driver")
    def test_error_se_informa_y_cierra_navegador(self, crear_driver, *_):
        datos = {k: v for k, v in DATOS.items() if k not in ("usuario", "contrasena")}
        calificacion = Calificacion.objects.create(**datos)
        ejecutar_calificacion(calificacion, "u", "p")
        calificacion.refresh_from_db()
        self.assertEqual((calificacion.estado, calificacion.mensaje), ("error", "Clave mala"))
        crear_driver.return_value.quit.assert_called_once()
