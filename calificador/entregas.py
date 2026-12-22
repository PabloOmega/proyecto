"""Descarga en carpetas, detección del formato y preparación de las entregas."""
import shutil
import tempfile
import zipfile
from pathlib import Path

from django.conf import settings

from .moodle import ErrorMoodle, descargar_archivo

# Formatos que internamente son un zip pero no son una entrega comprimida
EXTENSIONES_ZIP_DOCUMENTO = {
    ".docx", ".xlsx", ".pptx", ".odt", ".ods", ".odp", ".jar", ".apk", ".epub",
}
BOM_UTF16 = (b"\xff\xfe", b"\xfe\xff")
CABECERAS_BINARIAS = (b"%PDF", b"Rar!", b"7z\xbc\xaf", b"\x1f\x8b")
MAX_VISTA_PREVIA = 100_000


def detectar_formato(ruta):
    """Devuelve "zip", "texto" (código fuente en cualquier lenguaje) u "otro".

    Se mira el contenido y no solo la extensión, que puede ser incorrecta.
    """
    extension = ruta.suffix.lower()

    if zipfile.is_zipfile(ruta):
        return "otro" if extension in EXTENSIONES_ZIP_DOCUMENTO else "zip"

    contenido = ruta.read_bytes()
    if contenido.startswith(BOM_UTF16):
        return "texto"
    if b"\x00" in contenido or contenido.startswith(CABECERAS_BINARIAS):
        return "otro"
    if extension == ".zip":  # zip dañado
        return "otro"
    return "texto"


def preparar_entrega(ruta):
    """Descomprime la entrega si es un zip; el código fuente se deja tal cual."""
    formato = detectar_formato(ruta)

    if formato == "zip":
        try:
            with zipfile.ZipFile(ruta) as zip_ref:
                zip_ref.extractall(ruta.parent)
        except (zipfile.BadZipFile, RuntimeError, NotImplementedError) as e:
            raise ErrorMoodle(f"No se pudo descomprimir {ruta.name} (dañado o con contraseña).") from e
        ruta.unlink()
    elif formato == "otro":
        raise ErrorMoodle(f"El formato de la entrega no está soportado: {ruta.name}")


def guardar_entrega(session, urls, carpeta):
    """Descarga los archivos de un estudiante en `carpeta` (relativa a CARPETA_ENTREGAS).

    Devuelve las rutas relativas y los avisos sobre archivos que no se pudieron abrir.
    Una descarga anterior solo se sustituye cuando la nueva ha terminado bien.
    """
    raiz = settings.CARPETA_ENTREGAS
    raiz.mkdir(parents=True, exist_ok=True)
    avisos = []

    with tempfile.TemporaryDirectory(dir=raiz, prefix=".descarga-") as temporal:
        nueva = Path(temporal) / "entrega"
        nueva.mkdir()
        for url in urls:
            ruta = descargar_archivo(session, url, nueva)
            try:
                preparar_entrega(ruta)
            except ErrorMoodle as e:  # el archivo se conserva tal cual
                avisos.append(str(e))

        destino = raiz / carpeta
        if destino.exists():
            shutil.rmtree(destino)
        destino.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(nueva, destino)

    archivos = [r.relative_to(raiz).as_posix() for r in sorted(destino.rglob("*")) if r.is_file()]
    return archivos, avisos


def leer_archivos(rutas):
    """Datos de los archivos (rutas relativas) con vista previa de los que son texto."""
    archivos = []
    for relativa in rutas:
        ruta = settings.CARPETA_ENTREGAS / relativa
        if not ruta.is_file():
            continue
        archivo = {"ruta": relativa, "tamano": ruta.stat().st_size, "contenido": None}
        if detectar_formato(ruta) == "texto":
            archivo["contenido"] = decodificar(ruta.read_bytes()[:MAX_VISTA_PREVIA])
            archivo["recortado"] = archivo["tamano"] > MAX_VISTA_PREVIA
        archivos.append(archivo)
    return archivos


def decodificar(contenido):
    if contenido.startswith(BOM_UTF16):
        return contenido.decode("utf-16", errors="replace")
    try:
        return contenido.decode("utf-8-sig")
    except UnicodeDecodeError:  # habitual en editores de Windows
        return contenido.decode("cp1252", errors="replace")
