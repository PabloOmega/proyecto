"""Proceso de calificación, ejecutado en segundo plano."""
import logging
import threading

from django.db import connection

from . import moodle
from .entregas import guardar_entrega
from .models import Curso, Estudiante

logger = logging.getLogger(__name__)


def iniciar_calificacion(calificacion, usuario, contrasena):
    # La contraseña solo viaja en memoria hasta el hilo; nunca se guarda
    threading.Thread(
        target=ejecutar_calificacion, args=(calificacion, usuario, contrasena), daemon=True
    ).start()


def ejecutar_calificacion(calificacion, usuario, contrasena):
    Estado = calificacion.Estado
    driver = None
    try:
        calificacion.informar("Abriendo el navegador…")
        driver = moodle.crear_driver()

        calificacion.informar("Iniciando sesión en Moodle…")
        moodle.iniciar_sesion(driver, calificacion.url, usuario, contrasena)

        calificacion.informar("Buscando el curso…")
        curso_id, nombre, url_curso = moodle.buscar_curso(
            driver, calificacion.url, calificacion.nombre_curso
        )
        calificacion.curso, _ = Curso.objects.update_or_create(
            url=calificacion.url, moodle_id=curso_id, defaults={"nombre": nombre}
        )

        calificacion.informar("Buscando la actividad…")
        calificacion.actividad, url_actividad = moodle.buscar_actividad(
            driver, url_curso, calificacion.seccion, calificacion.actividad
        )
        calificacion.save(update_fields=["curso", "actividad"])

        calificacion.informar("Buscando las entregas…")
        entregas = moodle.buscar_entregas(driver, url_actividad)
        descargar_entregas(calificacion, moodle.obtener_sesion(driver), entregas)
    except moodle.ErrorMoodle as e:
        calificacion.informar(str(e), Estado.ERROR)
    except Exception:
        logger.exception("Falló la calificación %s", calificacion.pk)
        calificacion.informar(
            "Ocurrió un error inesperado. El detalle está en la consola del servidor.", Estado.ERROR
        )
    finally:
        if driver:
            driver.quit()
        connection.close()


def descargar_entregas(calificacion, session, entregas):
    """Descarga la entrega de cada estudiante; el fallo de una no detiene a las demás."""
    descargadas = 0
    avisos = []
    for i, entrega in enumerate(entregas, start=1):
        calificacion.informar(f"Descargando entrega {i} de {len(entregas)}: {entrega.nombre}…")
        estudiante, _ = Estudiante.objects.update_or_create(
            curso=calificacion.curso,
            moodle_id=entrega.moodle_id,
            defaults={"nombre": entrega.nombre},
        )
        try:
            archivos, avisos_entrega = guardar_entrega(
                session, entrega.urls, f"{calificacion.carpeta}/{estudiante.carpeta}"
            )
        except (moodle.ErrorMoodle, OSError) as e:
            logger.warning("No se pudo guardar una entrega", exc_info=True)
            detalle = str(e) if isinstance(e, moodle.ErrorMoodle) else "No se pudo guardar en el disco."
            avisos.append(f"{entrega.nombre}: {detalle}")
            continue

        estudiante.registrar_archivos(calificacion.carpeta, archivos)
        avisos += [f"{entrega.nombre}: {aviso}" for aviso in avisos_entrega]
        descargadas += 1

    if not descargadas:
        raise moodle.ErrorMoodle("\n".join(["No se pudo descargar ninguna entrega.", *avisos]))
    resumen = f"Entregas descargadas: {descargadas} de {len(entregas)}."
    calificacion.informar("\n".join([resumen, *avisos]), calificacion.Estado.COMPLETADA)
