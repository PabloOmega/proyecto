from django.urls import path

from . import views

app_name = "calificador"

urlpatterns = [
    path("", views.nueva, name="nueva"),
    path("calificaciones/<uuid:pk>/", views.detalle, name="detalle"),
]
