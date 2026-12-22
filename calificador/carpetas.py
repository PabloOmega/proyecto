"""Nombres de archivo y carpeta válidos en Windows, macOS y Linux."""
import hashlib
import re
import unicodedata

MAX_CARPETA = 50  # Windows limita la ruta completa a 260 caracteres
RESERVADOS = re.compile(r"(con|prn|aux|nul|com\d|lpt\d)(\..*)?", re.IGNORECASE)


def nombre_seguro(nombre):
    """Quita los caracteres que no se admiten en un nombre de archivo."""
    nombre = unicodedata.normalize("NFC", nombre)
    nombre = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", nombre)
    nombre = " ".join(nombre.split()).rstrip(". ")
    if RESERVADOS.fullmatch(nombre):
        nombre = f"_{nombre}"
    return nombre or "sin nombre"


def nombre_carpeta(nombre):
    seguro = nombre_seguro(nombre)
    if len(seguro) <= MAX_CARPETA:
        return seguro
    # El resumen evita que dos nombres largos con el mismo comienzo compartan carpeta
    resumen = hashlib.sha256(nombre.encode()).hexdigest()[:6]
    return f"{seguro[:MAX_CARPETA - 7].rstrip('. ')} {resumen}"
