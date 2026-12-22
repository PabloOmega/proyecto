from datetime import timedelta

from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from .entregas import leer_archivos
from .forms import CalificacionForm
from .models import Calificacion
from .tareas import iniciar_calificacion

# Si no hay avances en este tiempo, el servidor se reinició a mitad del proceso
TIEMPO_SIN_AVANCE = timedelta(minutes=5)


def nueva(request):
    form = CalificacionForm(request.POST or None)
    if form.is_valid():
        calificacion = form.save()
        iniciar_calificacion(
            calificacion, form.cleaned_data["usuario"], form.cleaned_data["contrasena"]
        )
        return redirect("calificador:detalle", pk=calificacion.pk)
    return render(request, "calificador/nueva.html", {"form": form})


def detalle(request, pk):
    calificacion = get_object_or_404(Calificacion, pk=pk)
    Estado = Calificacion.Estado

    if (
        calificacion.estado == Estado.EN_PROCESO
        and timezone.now() - calificacion.actualizada > TIEMPO_SIN_AVANCE
    ):
        calificacion.informar("El proceso se interrumpió. Vuelve a iniciarlo.", Estado.ERROR)

    contexto = {"calificacion": calificacion}
    if calificacion.estado == Estado.COMPLETADA:
        contexto |= contexto_estudiante(calificacion, request.GET.get("estudiante"))
    return render(request, "calificador/detalle.html", contexto)


def contexto_estudiante(calificacion, elegido):
    """Datos del estudiante elegido (el primero si no se indica) y de sus vecinos."""
    estudiantes = calificacion.estudiantes()
    if not estudiantes:
        return {"archivos": leer_archivos(calificacion.archivos_antiguos())}

    posicion = 0
    if elegido is not None:
        ids = [str(e.pk) for e in estudiantes]
        if elegido not in ids:
            raise Http404("El estudiante no tiene entrega en esta actividad.")
        posicion = ids.index(elegido)

    estudiante = estudiantes[posicion]
    return {
        "estudiante": estudiante,
        "archivos": leer_archivos(estudiante.archivos_en(calificacion.carpeta)),
        "posicion": posicion + 1,
        "total": len(estudiantes),
        "anterior": estudiantes[posicion - 1] if posicion else None,
        "siguiente": estudiantes[posicion + 1] if posicion + 1 < len(estudiantes) else None,
    }
