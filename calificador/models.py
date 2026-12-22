import unicodedata
import uuid

from django.conf import settings
from django.db import models

from .carpetas import nombre_carpeta


def carpeta_libre(nombre, usadas):
    """Nombre de carpeta para `nombre` que no choca con las usadas (Windows ignora mayúsculas)."""
    base = candidata = nombre_carpeta(nombre)
    usadas = {c.casefold() for c in usadas}
    n = 2
    while candidata.casefold() in usadas:
        candidata = f"{base} ({n})"
        n += 1
    return candidata


class Curso(models.Model):
    url = models.URLField("URL del sitio")
    moodle_id = models.PositiveIntegerField("id en Moodle")
    nombre = models.CharField(max_length=255)
    carpeta = models.CharField(max_length=100, unique=True, editable=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["url", "moodle_id"], name="curso_unico_por_sitio"),
        ]

    def __str__(self):
        return self.nombre

    def save(self, *args, **kwargs):
        if not self.carpeta:
            self.carpeta = carpeta_libre(
                self.nombre, Curso.objects.values_list("carpeta", flat=True)
            )
        super().save(*args, **kwargs)


class Estudiante(models.Model):
    curso = models.ForeignKey(Curso, on_delete=models.CASCADE, related_name="estudiantes")
    moodle_id = models.PositiveIntegerField("id en Moodle")
    nombre = models.CharField(max_length=255)
    carpeta = models.CharField(max_length=100, editable=False)
    # Rutas relativas a CARPETA_ENTREGAS, de todas las actividades del curso
    archivos = models.JSONField("archivos descargados", default=list, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["curso", "moodle_id"], name="estudiante_unico_por_curso"),
            models.UniqueConstraint(fields=["curso", "carpeta"], name="carpeta_unica_por_curso"),
        ]

    def __str__(self):
        return self.nombre

    def save(self, *args, **kwargs):
        if not self.carpeta:
            self.carpeta = carpeta_libre(
                self.nombre, self.curso.estudiantes.values_list("carpeta", flat=True)
            )
        super().save(*args, **kwargs)

    def archivos_en(self, carpeta):
        """Archivos del estudiante dentro de una carpeta de actividad (ruta relativa)."""
        return [a for a in self.archivos if a.startswith(f"{carpeta}/")]

    def registrar_archivos(self, carpeta, archivos):
        """Sustituye los archivos de esa actividad y conserva los de las demás."""
        anteriores = set(self.archivos_en(carpeta))
        self.archivos = [a for a in self.archivos if a not in anteriores] + archivos
        self.save(update_fields=["archivos"])


class Calificacion(models.Model):
    """Una solicitud de calificación. Las credenciales de Moodle no se guardan."""

    class Estado(models.TextChoices):
        EN_PROCESO = "en_proceso", "En proceso"
        COMPLETADA = "completada", "Completada"
        ERROR = "error", "Error"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    url = models.URLField("URL del sitio")
    nombre_curso = models.CharField("nombre del curso", max_length=255)
    seccion = models.PositiveIntegerField("número de sección")
    actividad = models.CharField("nombre de la actividad", max_length=255)
    instrucciones = models.TextField("instrucciones de la actividad")
    # Se completa al encontrarlo en Moodle
    curso = models.ForeignKey(
        Curso, on_delete=models.SET_NULL, null=True, editable=False, related_name="calificaciones"
    )
    estado = models.CharField(max_length=20, choices=Estado, default=Estado.EN_PROCESO)
    mensaje = models.TextField(blank=True)
    creada = models.DateTimeField(auto_now_add=True)
    actualizada = models.DateTimeField(auto_now=True)

    @property
    def carpeta(self):
        """curso/sección/actividad, relativa a CARPETA_ENTREGAS."""
        return f"{self.curso.carpeta}/Sección {self.seccion}/{nombre_carpeta(self.actividad)}"

    def estudiantes(self):
        """Estudiantes con archivos descargados en esta actividad, por orden alfabético."""
        if not self.curso:
            return []
        carpeta = self.carpeta
        return sorted(
            (e for e in self.curso.estudiantes.all() if e.archivos_en(carpeta)),
            key=lambda e: (unicodedata.normalize("NFKD", e.nombre).casefold(), e.pk),
        )

    def archivos_antiguos(self):
        """Calificaciones anteriores a los modelos Curso y Estudiante: temp/<id>/"""
        raiz = settings.CARPETA_ENTREGAS
        return [
            r.relative_to(raiz).as_posix()
            for r in sorted((raiz / str(self.pk)).rglob("*")) if r.is_file()
        ]

    def informar(self, mensaje, estado=None):
        self.mensaje = mensaje
        if estado:
            self.estado = estado
        self.save(update_fields=["mensaje", "estado", "actualizada"])
