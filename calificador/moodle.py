"""Navegación por Moodle y descarga de entregas."""
from dataclasses import dataclass
from urllib.parse import parse_qs, unquote, urlencode, urlparse

import requests
from django.conf import settings
from selenium import webdriver
from selenium.common.exceptions import TimeoutException, WebDriverException
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

from .carpetas import nombre_seguro


class ErrorMoodle(Exception):
    """Problema que se puede explicar directamente al docente."""


# Texto y dirección de los enlaces, sin los textos ocultos que añade Moodle ("Tarea")
JS_ENLACES = """
return [...document.querySelectorAll(arguments[0])].map(a => {
    const copia = a.cloneNode(true);
    copia.querySelectorAll('.accesshide, .visually-hidden, .sr-only').forEach(e => e.remove());
    return [copia.textContent.replace(/\\s+/g, ' ').trim(), a.href];
});
"""

# Archivos entregados en la página: [id del estudiante, nombre, dirección del archivo].
# Cada estudiante es una fila «userN»; los archivos van en una tabla anidada dentro de ella.
JS_ENTREGAS = """
const filas = [...document.querySelectorAll('tr')].filter(f => /(^|\\s)user\\d+(\\s|$)/.test(f.className));
return filas.map(fila => {
    const id = Number(fila.className.match(/(?:^|\\s)user(\\d+)/)[1]);
    let nombre = '';
    for (const a of fila.querySelectorAll("a[href*='/user/view.php'], a[href*='/user/profile.php']")) {
        const copia = a.cloneNode(true);
        copia.querySelectorAll('.userinitials, .accesshide, .visually-hidden, .sr-only').forEach(e => e.remove());
        nombre = nombre || copia.textContent.replace(/\\s+/g, ' ').trim();
    }
    const archivos = [...fila.querySelectorAll("a[href*='/assignsubmission_file/submission_files/']")];
    return [id, nombre, archivos.map(a => a.href)];
});
"""


@dataclass
class Entrega:
    moodle_id: int
    nombre: str
    urls: list


def crear_driver():
    options = webdriver.EdgeOptions()
    if settings.NAVEGADOR_VISIBLE:
        options.add_argument("--start-maximized")
    else:
        options.add_argument("--headless=new")
        options.add_argument("--window-size=1920,1080")
    # Sin Service, Selenium obtiene el driver que corresponde a la versión de Edge instalada
    return webdriver.Edge(options=options)


def elegir_enlace(enlaces, nombre, tipo):
    """Devuelve (nombre en Moodle, URL) del enlace; admite un nombre parcial si no es ambiguo."""
    buscado = " ".join(nombre.split()).casefold()
    enlaces = [(texto, url) for texto, url in enlaces if texto]
    exactos = {url: texto for texto, url in enlaces if texto.casefold() == buscado}
    parciales = {url: texto for texto, url in enlaces if buscado in texto.casefold()}
    encontrados = exactos or parciales

    if not encontrados:
        raise ErrorMoodle(f"No se encontró {tipo} «{nombre}».")
    if len(encontrados) > 1:
        opciones = ", ".join(f"«{texto}»" for texto in encontrados.values())
        raise ErrorMoodle(f"Hay más de una coincidencia para {tipo} «{nombre}»: {opciones}.")
    [(url, texto)] = encontrados.items()
    return texto, url


def iniciar_sesion(driver, url, usuario, contrasena):
    try:
        driver.get(f"{url}/login/index.php")
    except WebDriverException as e:
        raise ErrorMoodle(f"No se pudo abrir {url}. Revisa la dirección del sitio.") from e

    try:
        WebDriverWait(driver, 20).until(EC.element_to_be_clickable((By.ID, "loginbtn")))
    except TimeoutException as e:
        raise ErrorMoodle(f"No se encontró el formulario de acceso de Moodle en {url}.") from e

    driver.find_element(By.ID, "username").send_keys(usuario)
    driver.find_element(By.ID, "password").send_keys(contrasena)
    driver.find_element(By.ID, "loginbtn").click()

    try:
        WebDriverWait(driver, 20).until_not(EC.url_contains("/login/index.php"))
    except TimeoutException as e:
        raise ErrorMoodle("No se pudo iniciar sesión. Revisa el usuario y la contraseña.") from e


def buscar_curso(driver, url, curso):
    """Devuelve (id, nombre, URL) del curso."""
    driver.get(f"{url}/course/search.php?{urlencode({'search': curso})}")
    enlaces = driver.execute_script(JS_ENLACES, "#region-main a[href*='/course/view.php']")
    nombre, url_curso = elegir_enlace(enlaces, curso, "el curso")
    return int(parse_qs(urlparse(url_curso).query)["id"][0]), nombre, url_curso


def buscar_actividad(driver, url_curso, seccion, actividad):
    """Devuelve (nombre, URL) de la tarea."""
    driver.get(f"{url_curso}&section={seccion}")

    contenedor = "#region-main"
    if driver.find_elements(By.CSS_SELECTOR, "#region-main li[id^='section-']"):
        contenedor = f"#region-main #section-{seccion}"
        if not driver.find_elements(By.CSS_SELECTOR, contenedor):
            raise ErrorMoodle(f"El curso no tiene la sección {seccion}.")

    enlaces = driver.execute_script(JS_ENLACES, f"{contenedor} a[href*='/mod/assign/view.php']")
    return elegir_enlace(enlaces, actividad, f"en la sección {seccion} la tarea")


def buscar_entregas(driver, url_actividad):
    """Devuelve las entregas con archivos de todos los estudiantes, página por página."""
    entregas = {}
    vistos = set()
    pagina = 0
    while True:
        driver.get(f"{url_actividad}&action=grading&page={pagina}")
        filas = driver.execute_script(JS_ENTREGAS)
        nuevas = [fila for fila in filas if fila[0] not in vistos]
        if not nuevas:  # se acabaron las páginas
            break
        for moodle_id, nombre, urls in nuevas:
            vistos.add(moodle_id)
            if urls:
                # Con calificación anónima Moodle no muestra el nombre
                entregas[moodle_id] = Entrega(moodle_id, nombre or f"Participante {moodle_id}", urls)
        pagina += 1

    if not entregas:
        raise ErrorMoodle(
            "No hay archivos entregados en la actividad, o el usuario no tiene permiso para calificarla."
        )
    return list(entregas.values())


def obtener_sesion(driver):
    session = requests.Session()
    for cookie in driver.get_cookies():
        session.cookies.set(
            cookie["name"],
            cookie["value"],
            domain=cookie.get("domain"),
            path=cookie.get("path", "/"),
        )
    return session


def descargar_archivo(session, url, carpeta):
    try:
        respuesta = session.get(url, timeout=60)
        respuesta.raise_for_status()
    except requests.RequestException as e:
        raise ErrorMoodle("No se pudo descargar la entrega desde Moodle.") from e

    # Sin sesión válida Moodle responde 200 con la página de login en lugar del archivo
    if "/login/" in urlparse(respuesta.url).path:
        raise ErrorMoodle("Moodle pidió iniciar sesión de nuevo al descargar la entrega.")

    # .../submission_files/<id de la entrega>/[subcarpetas/]archivo
    partes = urlparse(url).path.split("/submission_files/", 1)[1].split("/")[1:]
    ruta = carpeta.joinpath(*(nombre_seguro(unquote(parte)) for parte in partes))
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_bytes(respuesta.content)
    return ruta
