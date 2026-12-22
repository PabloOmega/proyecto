import re

from django import forms

from .models import Calificacion


class CalificacionForm(forms.ModelForm):
    url = forms.URLField(
        label="URL del sitio",
        assume_scheme="https",
        widget=forms.URLInput(attrs={"placeholder": "https://aula.ejemplo.edu"}),
    )
    usuario = forms.CharField(widget=forms.TextInput(attrs={"autocomplete": "username"}))
    contrasena = forms.CharField(
        label="Contraseña",
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
        help_text="Se usa solo para esta calificación y no se guarda.",
    )

    class Meta:
        model = Calificacion
        fields = ["url", "usuario", "contrasena", "nombre_curso", "seccion", "actividad", "instrucciones"]
        help_texts = {
            "nombre_curso": "Tal como aparece en Moodle.",
            "seccion": "Posición dentro del curso: «General» es 0, la siguiente es 1, etc.",
            "actividad": "Tal como aparece en Moodle.",
        }
        widgets = {"instrucciones": forms.Textarea(attrs={"rows": 8})}

    def clean_url(self):
        # Permite pegar la dirección de cualquier página del aula virtual
        url = re.split(r"/(?:login|course|my|mod)(?:/|$)|/index\.php|[?#]", self.cleaned_data["url"])[0]
        return url.rstrip("/")
