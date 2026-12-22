import django.db.models.deletion
from django.db import migrations, models


def conservar_nombre(apps, schema_editor):
    """El nombre del estudiante deja de ser texto; en las calificaciones antiguas pasa al mensaje."""
    Calificacion = apps.get_model("calificador", "Calificacion")
    for calificacion in Calificacion.objects.exclude(estudiante=""):
        calificacion.mensaje = f"{calificacion.mensaje} Estudiante: {calificacion.estudiante}.".strip()
        calificacion.save(update_fields=["mensaje"])


class Migration(migrations.Migration):

    dependencies = [
        ("calificador", "0002_calificacion_estudiante"),
    ]

    operations = [
        migrations.CreateModel(
            name="Curso",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("url", models.URLField(verbose_name="URL del sitio")),
                ("moodle_id", models.PositiveIntegerField(verbose_name="id en Moodle")),
                ("nombre", models.CharField(max_length=255)),
                ("carpeta", models.CharField(editable=False, max_length=100, unique=True)),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(fields=("url", "moodle_id"), name="curso_unico_por_sitio"),
                ],
            },
        ),
        migrations.CreateModel(
            name="Estudiante",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("moodle_id", models.PositiveIntegerField(verbose_name="id en Moodle")),
                ("nombre", models.CharField(max_length=255)),
                ("carpeta", models.CharField(editable=False, max_length=100)),
                ("archivos", models.JSONField(blank=True, default=list, verbose_name="archivos descargados")),
                ("curso", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="estudiantes", to="calificador.curso")),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(fields=("curso", "moodle_id"), name="estudiante_unico_por_curso"),
                    models.UniqueConstraint(fields=("curso", "carpeta"), name="carpeta_unica_por_curso"),
                ],
            },
        ),
        migrations.RenameField("calificacion", "curso", "nombre_curso"),
        migrations.AddField(
            model_name="calificacion",
            name="curso",
            field=models.ForeignKey(editable=False, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="calificaciones", to="calificador.curso"),
        ),
        migrations.RunPython(conservar_nombre, migrations.RunPython.noop),
        migrations.RemoveField("calificacion", "estudiante"),
        migrations.AddField(
            model_name="calificacion",
            name="estudiante",
            field=models.ForeignKey(editable=False, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+", to="calificador.estudiante", verbose_name="estudiante que se muestra"),
        ),
    ]
