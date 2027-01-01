"""Prueba de lectura de listados SOL. No usa el token SIRE ni almacena sesiones."""
from __future__ import annotations

from dataclasses import dataclass
import re
from time import monotonic, sleep
from urllib.parse import unquote, urlsplit

MENU_HOST = "e-menu.sunat.gob.pe"
MENU_PATH = "/cl-ti-itmenu/MenuInternet.htm"
MENU_URL = f"https://{MENU_HOST}{MENU_PATH}?pestana=*&agrupacion=*"
BUZON_URL = f"https://{MENU_HOST}{MENU_PATH}?action=buzon&s=ww1"
LOGIN_HOST = "api-seguridad.sunat.gob.pe"
BUZON_HOST = "ww1.sunat.gob.pe"
BUZON_ROOT = "/ol-ti-itvisornoti/"
LIST_PATH = BUZON_ROOT + "visor/listNotiMenPag"
PAGINAS_VISOR = frozenset({BUZON_ROOT + "visor", BUZON_ROOT + "visor/master"})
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
    return path.rstrip("/") in {BUZON_ROOT.rstrip("/"), *PAGINAS_VISOR} or bool(
        re.search(r"\.(?:html?|js|css|png|jpe?g|gif|svg|ico|woff2?|ttf|webp)$", path)
    )


def instalar_barrera(context, rutas_bloqueadas: set[str] | None = None,
                     *, politica=None) -> dict[str, int]:
    bloqueos = {"detalle": 0, "otros": 0}

    def interceptar(route):
        req = route.request
        if ((politica is None or politica(req))
                and permitir_solicitud(req.url, req.method, req.resource_type)):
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
    if datos.get("estadoRespuesta") is not None:
        # En la respuesta de listado observada, estadoRespuesta es null.
        # No interpretar una respuesta semántica distinta como bandeja vacía.
        raise BuzonLabError("SUNAT informó un estado de listado no reconocido.")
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
    return _origen(frame.url, BUZON_HOST) and _path(frame.url).rstrip("/") in PAGINAS_VISOR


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


def _unico_visible(locator):
    visibles = [locator.nth(i) for i in range(min(locator.count(), 20)) if locator.nth(i).is_visible()]
    return visibles[0] if len(visibles) == 1 else None


def _origen_metodo(url: str) -> bool:
    return any(_origen(url, host) for host in (LOGIN_HOST, MENU_HOST))


def _metodo_autenticacion(page):
    """Reconoce solamente la pantalla oficial que ofrece AMBOS métodos.

    Devuelve (frame, opción) si el título y las dos opciones son visibles.
    Nunca selecciona un método cuando SUNAT exige una verificación en otra
    pantalla, cuando la opción está ausente o en un origen no oficial.
    """
    titulo = re.compile(r"^\s*M[eé]todo de Autenticaci[oó]n\s*$", re.I)
    con_codigo = re.compile(r"^\s*Continuar con c[oó]digo seguro\s*$", re.I)
    sin_codigo = re.compile(r"^\s*Continuar sin c[oó]digo\s*$", re.I)
    for frame in page.frames:
        if not _origen_metodo(frame.url):
            continue
        encabezado = _unico_visible(frame.get_by_text(titulo))
        con = _unico_visible(frame.get_by_text(con_codigo))
        sin = _unico_visible(frame.get_by_text(sin_codigo))
        if encabezado is None or con is None or sin is None:
            continue
        # Preferir un control accesible. El portal también puede presentar
        # la opción como una tarjeta con el texto dentro de un enlace/div.
        nombre = re.compile(r"^\s*Continuar sin c[oó]digo(?:\s|$)", re.I)
        for rol in ("button", "link"):
            control = _unico_visible(frame.get_by_role(rol, name=nombre))
            if control is not None:
                return frame, control
        return frame, sin
    return None


def _esperar_menu_sol(page, *, visible: bool, preferir_sin_codigo: bool, etapa, comprobar=lambda: None):
    from playwright.sync_api import Error as BrowserError
    seleccion_realizada = False

    def consultar_estado():
        nonlocal seleccion_realizada
        comprobar()
        try:
            metodo = _metodo_autenticacion(page)
            autenticado = _menu_autenticado(page) if metodo is None else False
        except BrowserError:
            # Puede cambiar el documento mientras se buscan los elementos.
            return False
        if metodo is None:
            return autenticado
        frame, control = metodo
        if preferir_sin_codigo and not seleccion_realizada:
            if not _origen_metodo(frame.url) or not control.is_enabled():
                return False
            # El clic se realiza UNA vez en la opción publicada por SUNAT.
            # Si el clic falla, no se reenvía ni se intenta otra vía.
            seleccion_realizada = True
            etapa("Seleccionando Continuar sin código (opción ofrecida por SUNAT)")
            control.click(timeout=10000, no_wait_after=True)
            etapa("Esperando menú autenticado después de elegir el método")
        return False

    return bool(_esperar(consultar_estado, 120 if visible else 35,
                         lambda: page.wait_for_timeout(250)))


def _menu_autenticado(page) -> bool:
    if not _origen(page.url, MENU_HOST) or _path(page.url) != MENU_PATH.lower():
        return False
    # La URL del menú sola no prueba autenticación: requiere un indicador
    # visible del menú autenticado antes de consultar el buzón.
    for frame in page.frames:
        if not _origen(frame.url, MENU_HOST):
            continue
        indicadores = (
            re.compile(r"Buz[oó]n\s+Electr[oó]nico", re.I),
            re.compile(r"Bienvenido|^Salir$|^Cerrar sesi[oó]n$", re.I),
        )
        visibles = []
        for patron in indicadores:
            loc = frame.get_by_text(patron)
            visibles.append(any(loc.nth(i).is_visible() for i in range(min(loc.count(), 20))))
        if all(visibles):
            return True
    return False


# No publicar excepciones de Playwright: pueden contener la URL de login,
# argumentos de fill, cookies u otros datos personales. Solo categorías fijas.
ERRORES_RED = frozenset({
    "ERR_ABORTED", "ERR_CONNECTION_RESET", "ERR_NAME_NOT_RESOLVED",
    "ERR_CERT_AUTHORITY_INVALID", "ERR_CERT_DATE_INVALID", "ERR_CERT_COMMON_NAME_INVALID",
    "ERR_CONNECTION_TIMED_OUT", "ERR_TIMED_OUT", "ERR_PROXY_CONNECTION_FAILED",
    "ERR_TUNNEL_CONNECTION_FAILED", "ERR_CONNECTION_CLOSED", "ERR_CONNECTION_REFUSED",
    "ERR_BLOCKED_BY_CLIENT", "ERR_BLOCKED_BY_RESPONSE", "ERR_HTTP_RESPONSE_CODE_FAILURE",
    "ERR_INTERNET_DISCONNECTED", "ERR_TOO_MANY_REDIRECTS", "ERR_SSL_PROTOCOL_ERROR",
    "ERR_ADDRESS_UNREACHABLE", "ERR_NETWORK_CHANGED", "ERR_EMPTY_RESPONSE", "ERR_FAILED",
})


def categoria_error_navegador(error: Exception) -> str:
    for codigo in re.findall(r"net::(ERR_[A-Z_]{1,70})", str(error)):
        if codigo in ERRORES_RED:
            return codigo
    if type(error).__name__ == "TimeoutError":
        return "TIEMPO_DE_ESPERA_AGOTADO"
    if type(error).__name__ == "TargetClosedError":
        return "VENTANA_O_NAVEGADOR_CERRADO"
    return "INTERACCION_NO_COMPLETADA"


def origen_diagnostico(page) -> str:
    """Identifica la superficie, nunca imprime URLs, rutas, queries ni hashes."""
    if page is None:
        return "sin página"
    try:
        for host in (MENU_HOST, LOGIN_HOST, BUZON_HOST):
            if _origen(page.url, host):
                return host
        return "origen no reconocido o página interna del navegador"
    except Exception:
        return "origen no disponible"


def _navegar_portal(page, url, *, visible: bool):
    from playwright.sync_api import Error as BrowserError
    try:
        # Esperar el inicio del documento, no todos los recursos del portal.
        # La siguiente fase espera los indicadores visibles de autenticación.
        respuesta = page.goto(url, wait_until="commit", timeout=45000)
    except BrowserError as error:
        if categoria_error_navegador(error) != "ERR_ABORTED":
            raise
        # Un redirect del propio portal puede interrumpir la navegación.
        # No volver a emitir el login ni aceptar destinos ajenos a SUNAT.
        if not _esperar(lambda: any(_origen(page.url, h) for h in (MENU_HOST, LOGIN_HOST, BUZON_HOST)),
                         5, lambda: page.wait_for_timeout(250)):
            raise
        return
    if respuesta is not None and respuesta.status >= 400:
        if not visible or respuesta.status not in (401, 403):
            raise BuzonLabError(f"El portal respondió HTTP {respuesta.status} durante la navegación.")
        # En modo visible una pantalla de validación oficial puede resolverse
        # de manera manual; no cambiar UA, TLS, ni protecciones del portal.


def conectar_sol(page, ruc: str, usuario: str, clave: str, *, visible: bool = False,
                 preferir_sin_codigo: bool = True, progreso=None, autenticado=None,
                 comprobar=lambda: None):
    if not re.fullmatch(r"[0-9]{11}", ruc) or not usuario.strip() or not clave:
        raise BuzonLabError("RUC o credenciales incompletos.")
    from playwright.sync_api import Error as BrowserError

    def etapa(nombre):
        comprobar()
        if progreso is not None:
            progreso(nombre)

    def durante_navegacion(check):
        try:
            return check()
        except BrowserError:
            return None

    def esperar_browser():
        comprobar()
        page.wait_for_timeout(250)

    etapa("Abriendo menú SOL")
    _navegar_portal(page, MENU_URL, visible=visible)
    etapa("Buscando formulario oficial")
    formulario = _esperar(lambda: durante_navegacion(lambda: _formulario(page)), 25, esperar_browser)
    if formulario is not None:
        frame, campos, boton = formulario
        etapa("Formulario reconocido; completando credenciales")
        # Comprobar origen de nuevo antes de cada llenado, y antes de enviar.
        for campo, valor in zip(campos, (ruc, usuario.strip(), clave)):
            comprobar()
            if not _origen(frame.url, LOGIN_HOST):
                raise BuzonLabError("Cambió el origen del formulario SOL; no se enviaron más datos.")
            campo.fill(valor, timeout=10000)
        if not _origen(frame.url, LOGIN_HOST):
            raise BuzonLabError("Cambió el origen del formulario SOL; no se envió el formulario.")
        etapa("Enviando credenciales una sola vez")
        boton.click(timeout=10000, no_wait_after=True)
    elif not visible:
        raise BuzonLabError("No se reconoció el formulario oficial de SOL. Prueba con --visible.")
    if visible and formulario is None:
        print("Completa el acceso SOL manualmente en el navegador visible para el RUC solicitado.", flush=True)
    if visible:
        if not preferir_sin_codigo:
            print("Elige el método con código seguro y completa personalmente la validación oficial.", flush=True)
        else:
            print("Si aparece una verificación obligatoria, complétala personalmente en SUNAT.", flush=True)
    etapa("Esperando menú autenticado")
    if not _esperar_menu_sol(page, visible=visible, preferir_sin_codigo=preferir_sin_codigo, etapa=etapa, comprobar=comprobar):
        raise BuzonLabError("No se confirmó el acceso al menú SOL. Verifica credenciales o validación requerida; no se reintentó el envío.")
    if autenticado is not None:
        autenticado()
    etapa("Comprobando identidad del menú")
    # Identidad independiente cuando el menú muestra el RUC como tal.
    rucs_visibles = set()
    for menu_frame in page.frames:
        if _origen(menu_frame.url, MENU_HOST):
            texto_menu = menu_frame.locator("body").inner_text(timeout=5000)
            rucs_visibles.update(re.findall(r"\bRUC\s*:\s*([0-9]{11})\b", texto_menu, re.I))
    if rucs_visibles and rucs_visibles != {ruc}:
        raise BuzonLabError("El RUC visible del menú no corresponde al seleccionado; se detuvo la prueba.")
    identidad_confirmada = ruc in rucs_visibles
    etapa("Abriendo visor del buzón con barrera de lectura")
    # Acceso conocido por la propia interfaz SOL del usuario. La barrera ya
    # está instalada y evita la apertura automática de mensajes.
    _navegar_portal(page, BUZON_URL, visible=visible)
    frame = _esperar(lambda: next((f for f in page.frames if _es_visor(f)), None), 30, esperar_browser)
    if frame is None:
        raise BuzonLabError("El menú se autenticó, pero no apareció el visor del buzón.")
    frame.wait_for_load_state("domcontentloaded", timeout=15000)
    if not _es_visor(frame):
        raise BuzonLabError("El visor cambió de origen antes de consultar las bandejas.")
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
