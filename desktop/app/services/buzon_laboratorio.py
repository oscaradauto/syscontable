"""Prueba de lectura de listados SOL. No usa el token SIRE ni almacena sesiones."""
from __future__ import annotations

from dataclasses import dataclass
import re
from time import monotonic, sleep
from urllib.parse import unquote, urlsplit

MENU_HOST = "e-menu.sunat.gob.pe"
MENU_PATH = "/cl-ti-itmenu/MenuInternet.htm"
MENU_URL = f"https://{MENU_HOST}{MENU_PATH}?pestana=*&agrupacion=*"
BUZON_URL = MENU_URL + "&exe=buzon"
LOGIN_HOST = "api-seguridad.sunat.gob.pe"
BUZON_HOST = "ww1.sunat.gob.pe"
BUZON_ROOT = "/ol-ti-itvisornoti/"
LIST_PATH = BUZON_ROOT + "visor/listNotiMenPag"
READ_PATHS = frozenset({LIST_PATH.lower(), BUZON_ROOT + "visor/ajax/listarcarpetas", BUZON_ROOT + "visor/listarcarpetas"})
STATIC_TYPES = frozenset({"document", "script", "stylesheet", "image", "font", "media"})
MAX_PAGES = 4


class BuzonLabError(RuntimeError):
    pass


@dataclass(frozen=True)
class Mensaje:
    codigo: str
    asunto: str
    fecha: str
    adjuntos: int | None
    estado: str


@dataclass(frozen=True)
class Listado:
    tipo: int
    pagina: int
    records: int | None
    total: int | None
    mensajes: tuple[Mensaje, ...]


def _path(url: str) -> str:
    # Normaliza también nombres codificados antes de aplicar la barrera.
    return unquote(urlsplit(url).path).lower()


def permitir_solicitud(url: str, method: str, resource_type: str) -> bool:
    """Bloquea detalle y modificaciones del visor antes de ir al servidor.

    El resto del tráfico normal del login no se modifica. Para el visor se
    permiten solo navegación/recursos estáticos GET y lecturas identificadas.
    Una versión nueva del portal puede necesitar ampliar la lista auditada.
    """
    parsed = urlsplit(url)
    path = _path(url)
    # El visor abre el primer detalle automáticamente. Bloquear incluso si
    # cambian el host o la capitalización, independientemente del método.
    if "obtenerdetallenotimen" in path or "obtenerdetallenotimen" in unquote(parsed.query).lower():
        return False
    if BUZON_ROOT not in path:
        return True
    if parsed.scheme != "https" or parsed.hostname != BUZON_HOST or parsed.port not in (None, 443):
        return False
    if method.upper() not in {"GET", "HEAD"}:
        return False
    # Las rutas de lectura conocidas no aceptan navegación ni descarga.
    if path in READ_PATHS:
        return resource_type in {"xhr", "fetch"} and method.upper() == "GET"
    if resource_type not in STATIC_TYPES:
        return False
    # Solo página inicial del visor o recursos estáticos; no endpoints
    # arbitrarios aunque el navegador los clasifique como navegación.
    return path.rstrip("/") in {BUZON_ROOT.rstrip("/"), BUZON_ROOT + "visor"} or bool(
        re.search(r"\.(?:html?|js|css|png|jpe?g|gif|svg|ico|woff2?|ttf|webp)$", path)
    )


def instalar_barrera(context, rutas_bloqueadas: set[str] | None = None) -> dict[str, int]:
    bloqueos = {"detalle": 0, "otros": 0}

    def interceptar(route):
        req = route.request
        if permitir_solicitud(req.url, req.method, req.resource_type):
            route.fallback()
        else:
            clave = "detalle" if "obtenerdetallenotimen" in unquote(req.url).lower() else "otros"
            bloqueos[clave] += 1
            if rutas_bloqueadas is not None and clave == "otros" and BUZON_ROOT in _path(req.url):
                nombre = _path(req.url).rstrip("/").rsplit("/", 1)[-1]
                if re.fullmatch(r"[a-z_]{1,70}", nombre):
                    rutas_bloqueadas.add(nombre)
            route.abort()

    # Debe instalarse antes de cualquier navegación, también para iframes.
    context.route("**/*", interceptar)
    return bloqueos


def _texto(valor: object, max_len: int = 500) -> str:
    if valor is None or isinstance(valor, (dict, list, bool)):
        return ""
    # Un asunto no debe insertar secuencias de control en la terminal.
    return " ".join("".join(c if c.isprintable() else " " for c in str(valor)).split())[:max_len]


def _entero(valor: object) -> int | None:
    if isinstance(valor, bool):
        return None
    if isinstance(valor, int) and valor >= 0:
        return valor
    if isinstance(valor, str) and re.fullmatch(r"[0-9]{1,12}", valor):
        return int(valor)
    return None


def interpretar_listado(datos: object, tipo: int, pagina: int) -> Listado:
    if not isinstance(datos, dict) or not isinstance(datos.get("rows"), list):
        raise BuzonLabError("SUNAT no devolvió el formato de listado esperado (rows).")
    if len(datos["rows"]) > 1000:
        raise BuzonLabError("SUNAT devolvió una cantidad inesperada de filas.")
    mensajes = []
    for fila in datos["rows"]:
        if not isinstance(fila, dict):
            raise BuzonLabError("SUNAT devolvió una fila con formato inesperado.")
        codigo = _texto(fila.get("codMensaje"), 40)
        if not re.fullmatch(r"[0-9]+", codigo):
            raise BuzonLabError("SUNAT devolvió una fila sin código válido.")
        mensajes.append(Mensaje(
            codigo, _texto(fila.get("desAsunto")),
            _texto(fila.get("fecPublica") or fila.get("fecEnvio"), 40),
            _entero(fila.get("cantidadArchAdj")), _texto(fila.get("indEstado"), 20),
        ))
    return Listado(tipo, pagina, _entero(datos.get("records")), _entero(datos.get("total")), tuple(mensajes))


def parametros_listado(tipo: int, pagina: int) -> dict[str, str]:
    if tipo not in (1, 2) or not 1 <= pagina <= MAX_PAGES:
        raise ValueError("Tipo o página fuera del alcance de la prueba.")
    return {"tipoMsj": str(tipo), "codCarpeta": "00", "codEtiqueta": "", "page": str(pagina),
            "des_asunto": "", "codMensaje": "", "tipoOrden": "NADA"}


def _origen(url: str, host: str) -> bool:
    p = urlsplit(url)
    return p.scheme == "https" and p.hostname == host and p.port in (None, 443) and p.username is None


def _es_visor(frame) -> bool:
    return _origen(frame.url, BUZON_HOST) and (_path(frame.url) == BUZON_ROOT + "visor" or _path(frame.url).startswith(BUZON_ROOT + "visor/"))


def _visible_unico(frame, nombre: str, rol: str):
    # Los nombres y placeholders son los que muestra el formulario SOL.
    locators = [frame.get_by_role(rol, name=nombre, exact=True)]
    if rol == "textbox":
        locators.extend([frame.get_by_label(nombre, exact=True), frame.get_by_placeholder(nombre, exact=True)])
    for locator in locators:
        visibles = [locator.nth(i) for i in range(min(locator.count(), 20)) if locator.nth(i).is_visible()]
        if len(visibles) == 1:
            return visibles[0]
        if len(visibles) > 1:
            return None
    return None


def _esperar(condicion, timeout: float, esperar=lambda: sleep(0.25)):
    limite = monotonic() + timeout
    while monotonic() < limite:
        encontrado = condicion()
        if encontrado:
            return encontrado
        esperar()
    return None


def _formulario(page):
    for frame in page.frames:
        if not _origen(frame.url, LOGIN_HOST):
            continue
        campos = [_visible_unico(frame, n, "textbox") for n in ("RUC", "Usuario", "Contraseña")]
        boton = _visible_unico(frame, "Iniciar sesión", "button") or _visible_unico(frame, "Iniciar Sesión", "button")
        if all(c is not None for c in campos) and boton is not None:
            if campos[2].get_attribute("type") == "password":
                return frame, campos, boton
    return None


def _menu_autenticado(page) -> bool:
    if not _origen(page.url, MENU_HOST) or _path(page.url) != MENU_PATH.lower():
        return False
    # La URL del menú sola no prueba autenticación: requiere un indicador
    # visible del menú autenticado antes de consultar el buzón.
    for frame in page.frames:
        if not _origen(frame.url, MENU_HOST):
            continue
        for patron in (re.compile(r"Buz[oó]n\s+Electr[oó]nico", re.I), re.compile(r"Bienvenido", re.I)):
            loc = frame.get_by_text(patron)
            if any(loc.nth(i).is_visible() for i in range(min(loc.count(), 20))):
                return True
    return False


def conectar_sol(page, ruc: str, usuario: str, clave: str, *, visible: bool = False):
    if not re.fullmatch(r"[0-9]{11}", ruc) or not usuario.strip() or not clave:
        raise BuzonLabError("RUC o credenciales incompletos.")
    page.goto(MENU_URL, wait_until="domcontentloaded", timeout=45000)
    from playwright.sync_api import Error as BrowserError

    def durante_navegacion(check):
        try:
            return check()
        except BrowserError:
            return None

    def esperar_browser():
        page.wait_for_timeout(250)

    formulario = _esperar(lambda: durante_navegacion(lambda: _formulario(page)), 25, esperar_browser)
    if formulario is not None:
        frame, campos, boton = formulario
        # Comprobar origen de nuevo antes de cada llenado, y antes de enviar.
        for campo, valor in zip(campos, (ruc, usuario.strip(), clave)):
            if not _origen(frame.url, LOGIN_HOST):
                raise BuzonLabError("Cambió el origen del formulario SOL; no se enviaron más datos.")
            campo.fill(valor, timeout=5000)
        if not _origen(frame.url, LOGIN_HOST):
            raise BuzonLabError("Cambió el origen del formulario SOL; no se envió el formulario.")
        boton.click(timeout=5000)
    elif not visible:
        raise BuzonLabError("No se reconoció el formulario oficial de SOL. Prueba con --visible.")
    if visible and formulario is None:
        print("Completa el acceso SOL manualmente en el navegador visible para el RUC solicitado.", flush=True)
    if visible:
        print("Si SUNAT solicita una validación, complétala en la ventana oficial para el mismo RUC.", flush=True)
    if not _esperar(lambda: durante_navegacion(lambda: _menu_autenticado(page)), 120 if visible else 35, esperar_browser):
        raise BuzonLabError("No se confirmó el acceso al menú SOL. Verifica credenciales o validación requerida; no se reintentó el envío.")
    # Identidad independiente cuando el menú muestra el RUC como tal.
    texto_menu = page.locator("body").inner_text(timeout=5000)
    rucs_visibles = set(re.findall(r"\bRUC\s*:\s*([0-9]{11})\b", texto_menu, re.I))
    if rucs_visibles and rucs_visibles != {ruc}:
        raise BuzonLabError("El RUC visible del menú no corresponde al seleccionado; se detuvo la prueba.")
    identidad_confirmada = ruc in rucs_visibles
    # Acceso conocido por la propia interfaz SOL del usuario. La barrera ya
    # está instalada y evita la apertura automática de mensajes.
    page.goto(BUZON_URL, wait_until="domcontentloaded", timeout=45000)
    frame = _esperar(lambda: next((f for f in page.frames if _es_visor(f)), None), 30, esperar_browser)
    if frame is None:
        raise BuzonLabError("El menú se autenticó, pero no apareció el visor del buzón.")
    return frame, identidad_confirmada


# Solicitud de mismo origen: no extrae cookies ni tokens del navegador.
_FETCH_LIST = """async ({path, query}) => {
  const url = new URL(path, location.origin);
  if (url.origin !== 'https://ww1.sunat.gob.pe') return {status: 0};
  Object.entries(query).forEach(([key, value]) => url.searchParams.set(key, value));
  try {
    const response = await fetch(url, {
      method: 'GET', credentials: 'same-origin', redirect: 'error',
      headers: {'Accept': 'application/json', 'X-Requested-With': 'XMLHttpRequest'},
      signal: AbortSignal.timeout(15000)
    });
    if (!response.ok) return {status: response.status};
    const mime = response.headers.get('content-type') || '';
    if (!mime.toLowerCase().includes('json')) return {status: response.status, invalid: true};
    const body = await response.text();
    if (body.length > 2000000) return {status: response.status, invalid: true};
    return {status: response.status, data: JSON.parse(body)};
  } catch (_) { return {status: 0}; }
}"""


def consultar_pagina(frame, tipo: int, pagina: int) -> Listado:
    if not _es_visor(frame):
        raise BuzonLabError("El visor ya no pertenece al origen esperado.")
    respuesta = frame.evaluate(_FETCH_LIST, {"path": LIST_PATH, "query": parametros_listado(tipo, pagina)})
    if not isinstance(respuesta, dict):
        raise BuzonLabError("Respuesta inesperada del navegador.")
    estado = respuesta.get("status")
    if estado in (401, 403):
        raise BuzonLabError(f"SUNAT no autorizó la lectura (HTTP {estado}).")
    if estado != 200:
        raise BuzonLabError(f"SUNAT no completó el listado (estado {_entero(estado) or 0}).")
    return interpretar_listado(respuesta.get("data"), tipo, pagina)


def consultar_bandejas(frame, paginas: int = 1) -> list[Listado]:
    if not 1 <= paginas <= MAX_PAGES:
        raise ValueError("Número de páginas fuera del alcance de la prueba.")
    resultados = []
    for tipo in (2, 1):
        vistos = set()
        for pagina in range(1, paginas + 1):
            if resultados:
                sleep(1.5)
            listado = consultar_pagina(frame, tipo, pagina)
            resultados.append(listado)
            codigos = {m.codigo for m in listado.mensajes}
            # total y endPage han tenido significados distintos: no usarlos
            # como certeza. Acotar consultas y detener una página repetida.
            if not codigos or codigos.issubset(vistos):
                break
            vistos.update(codigos)
    return resultados
