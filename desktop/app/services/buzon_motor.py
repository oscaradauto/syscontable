"""Fase 2: lectura experimental desde una sesión SOL aislada.

No es una API pública de Buzón. No exporta cookies, no usa OAuth SIRE para
el visor, no abre detalles ni adjuntos y no guarda datos en disco o MySQL.
"""
from __future__ import annotations

from dataclasses import dataclass
import os
import re
from time import monotonic
from urllib.parse import urlsplit

from desktop.app.services import buzon_laboratorio as lab
from desktop.app.services.buzon_preparacion import (
    CredencialesBuzon, EtapaBuzon, ProgresoBuzon,
)


@dataclass(frozen=True)
class EventoBuzon:
    completadas: int
    total: int
    mensaje: str

    @property
    def porcentaje(self) -> int:
        return self.completadas * 100 // self.total


@dataclass(frozen=True, repr=False)
class BandejaBuzon:
    tipo: int
    registros: tuple[lab.Mensaje, ...]
    paginas: int


@dataclass(frozen=True, repr=False)
class ResultadoBuzon:
    empresa_id: int
    ruc: str
    notificaciones: BandejaBuzon
    mensajes: BandejaBuzon


class MotorBuzonError(RuntimeError):
    """Solo mensajes seguros definidos en este módulo; sin excepciones originales."""

    def __init__(self, mensaje: str, completadas: int = 0, *, reintento_visible: bool = False):
        super().__init__(mensaje)
        self.completadas = completadas
        self.reintento_visible = reintento_visible


class BuzonCancelado(MotorBuzonError):
    pass


class IdentidadVisor:
    """Corrobora X-Ruc que envía la propia interfaz SOL, sin leer cookies.

    Se observa exclusivamente una respuesta HTTP 200 de una petición GET
    del visor oficial. El motor nunca crea ni sustituye ese encabezado.
    No es una certificación criptográfica del RUC: se usa en combinación
    con sesión SOL recién autenticada y la comprobación del menú.
    """
    def __init__(self, ruc: str):
        self._ruc = ruc
        self.confirmada = False
        self.discrepancia = False

    def observar(self, response):
        try:
            req = response.request
            if (response.status != 200 or req.method != "GET"
                    or req.resource_type not in ("xhr", "fetch")
                    or not lab._origen(req.url, lab.BUZON_HOST)
                    or lab._path(req.url) != lab.LIST_PATH.lower()
                    or not lab._es_visor(req.frame)):
                return
            valor = req.header_value("x-ruc")
            if valor is None:
                return
            if valor != self._ruc:
                self.discrepancia = True
            else:
                self.confirmada = True
        except Exception:
            # No divulgar cabeceras/URLs ni considerar un fallo como identidad.
            return

    def verificar(self, identidad_menu: bool):
        if self.discrepancia:
            raise lab.BuzonLabError("El RUC informado por el visor no corresponde a la empresa activa.")
        if not (identidad_menu or self.confirmada):
            raise lab.BuzonLabError("No se pudo corroborar el RUC de la empresa en el menú o visor oficial.")


class PoliticaLectura:
    """Orígenes HTTPS oficiales; al autenticar, solo navegación y lectura previstas."""
    def __init__(self):
        self.sesion_autenticada = False

    def __call__(self, req):
        try:
            url = urlsplit(req.url)
            host = url.hostname or ""
            if (url.scheme != "https" or url.port not in (None, 443)
                    or url.username is not None or url.password is not None
                    or not (host == "sunat.gob.pe" or host.endswith(".sunat.gob.pe"))):
                return False
            if not self.sesion_autenticada:
                return True
            if req.method not in ("GET", "HEAD"):
                return False
            ruta = lab._path(req.url)
            if host == lab.MENU_HOST and ruta == lab.MENU_PATH.lower():
                return req.resource_type == "document"
            if host == lab.BUZON_HOST and ruta.startswith(lab.BUZON_ROOT):
                return lab.permitir_solicitud(req.url, req.method, req.resource_type)
            # Recursos estáticos del portal. No permitir XHR/documentos
            # arbitrarios después de autenticar fuera del visor conocido.
            return req.resource_type in {"script", "stylesheet", "image", "font", "media"}
        except (ValueError, TypeError):
            return False


def recuperar_bandeja(frame, tipo: int, *, paginas_maximas=lab.MAX_PAGES,
                      comprobar=lambda: None, informar=lambda _: None) -> BandejaBuzon:
    """Solo éxito si el conteo informado concuerda con filas únicas recuperadas.

    Una página repetida, contador cambiante, vacío inesperado, límite o
    respuesta inválida no se considera bandeja completa.
    """
    if tipo not in (2, 1) or not 1 <= paginas_maximas <= lab.MAX_PAGES:
        raise ValueError("Alcance de lectura no válido.")
    registros = {}
    cantidad = None
    total_paginas = None
    nombre = "Notificaciones" if tipo == 2 else "Mensajes"

    for pagina in range(1, paginas_maximas + 1):
        comprobar()
        if pagina > 1:
            # Pausa acotada para no saturar el servicio; no modifica el avance.
            frame.page.wait_for_timeout(1500)
            comprobar()
        informar(f"{nombre}: consultando página {pagina}")
        listado = lab.consultar_pagina(frame, tipo, pagina)
        comprobar()
        if listado.tipo != tipo or listado.pagina != pagina or listado.records is None:
            raise lab.BuzonLabError(f"{nombre}: SUNAT no informó un conteo verificable.")
        if cantidad is None:
            cantidad = listado.records
            total_paginas = listado.total
        elif listado.records != cantidad or listado.total != total_paginas:
            raise lab.BuzonLabError(f"{nombre}: el conteo cambió durante la consulta.")
        for mensaje in listado.mensajes:
            if mensaje.codigo in registros:
                raise lab.BuzonLabError(f"{nombre}: SUNAT devolvió filas repetidas; listado incompleto.")
            registros[mensaje.codigo] = mensaje
        if len(registros) > cantidad:
            raise lab.BuzonLabError(f"{nombre}: las filas no coinciden con el conteo de SUNAT.")
        if len(registros) == cantidad:
            # El campo total observado representa el número de páginas.
            # Para una bandeja vacía puede ser 0 o 1; si está presente y
            # es incoherente no se da por completa.
            permitidos = {0, 1} if cantidad == 0 else {pagina}
            if total_paginas is not None and total_paginas not in permitidos:
                raise lab.BuzonLabError(f"{nombre}: el conteo de páginas no coincide.")
            return BandejaBuzon(tipo, tuple(registros.values()), pagina)
        if not listado.mensajes or (total_paginas is not None and pagina >= total_paginas):
            raise lab.BuzonLabError(f"{nombre}: faltan filas respecto al conteo de SUNAT.")
    raise lab.BuzonLabError(f"{nombre}: listado incompleto; alcanzado el límite de {paginas_maximas} páginas.")


def consultar_buzon(credenciales: CredencialesBuzon, *, empresa_id: int, ruc: str,
                    navegador: str = "msedge", visible: bool = False,
                    emitir=lambda _: None, cancelado=lambda: False,
                    conservar_reset_inicial: bool = False, _iniciar_playwright=None) -> ResultadoBuzon:
    """Ejecutar en un hilo de trabajo; devuelve una foto de las dos bandejas.

    El perfil se cierra al terminar. Salvo la devolución explícita por reset
    previo al formulario, las credenciales se descartan al terminar.
    _iniciar_playwright es un punto de inyección para pruebas
    sin red, no una opción de la interfaz ni un proveedor alternativo.
    """
    progreso = ProgresoBuzon()
    politica = PoliticaLectura()
    identidad = IdentidadVisor(ruc)
    etapa_actual = "Preparando credenciales"
    recuperar_sin_envio = False

    def informar(mensaje):
        nonlocal etapa_actual
        etapa_actual = mensaje
        emitir(EventoBuzon(progreso.completadas, progreso.total, mensaje))

    def comprobar():
        if cancelado():
            raise BuzonCancelado("Consulta del Buzón cancelada.", progreso.completadas)
        if identidad.discrepancia:
            raise lab.BuzonLabError("El RUC informado por el visor no corresponde a la empresa activa.")

    def completar(etapa, mensaje):
        comprobar()
        progreso.completar(etapa)
        informar(mensaje)

    def autenticado():
        politica.sesion_autenticada = True
        credenciales.invalidar()
        completar(EtapaBuzon.SESION_SOL_AUTENTICADA, "Sesión SOL autenticada")

    try:
        informar(etapa_actual)
        if (credenciales.empresa_id != empresa_id or credenciales.ruc != ruc
                or not re.fullmatch(r"[0-9]{11}", ruc)
                or not credenciales.usuario_sol.strip() or not credenciales.clave_sol.strip()):
            raise MotorBuzonError("No hay credenciales válidas para la empresa activa.")
        if navegador not in ("msedge", "chrome"):
            raise MotorBuzonError("Navegador no admitido.")
        completar(EtapaBuzon.CREDENCIALES_PREPARADAS, "Credenciales temporales preparadas")
        if os.environ.get("DEBUG") or os.environ.get("PWDEBUG"):
            raise MotorBuzonError("Desactiva DEBUG y PWDEBUG antes de probar el Buzón.", progreso.completadas)
        if _iniciar_playwright is None:
            try:
                from playwright.sync_api import sync_playwright
            except ImportError:
                raise MotorBuzonError("Falta Playwright. Instala requirements-buzon-lab.txt.",
                                      progreso.completadas) from None
            _iniciar_playwright = sync_playwright
        with _iniciar_playwright() as pw:
            informar("Iniciando navegador visible" if visible else "Iniciando navegador en segundo plano")
            navegador_sol = pw.chromium.launch(channel=navegador, headless=not visible, timeout=30000, chromium_sandbox=True)
            try:
                context = navegador_sol.new_context(service_workers="block", accept_downloads=False)
                try:
                    lab.instalar_barrera(context, politica=politica)
                    context.on("response", identidad.observar)
                    page = context.new_page()
                    frame, identidad_menu = lab.conectar_sol(
                        page, ruc, credenciales.usuario_sol, credenciales.clave_sol,
                        visible=visible, preferir_sin_codigo=True, progreso=informar,
                        autenticado=autenticado, comprobar=comprobar,
                    )
                    # Si el menú no muestra el RUC, esperar solo el tráfico
                    # espontáneo del propio visor. No inyectar X-Ruc ni leer
                    # valores de sesión del navegador.
                    limite = monotonic() + 8
                    while not (identidad_menu or identidad.confirmada or identidad.discrepancia) and monotonic() < limite:
                        comprobar()
                        page.wait_for_timeout(250)
                    identidad.verificar(identidad_menu)
                    completar(EtapaBuzon.VISOR_EMPRESA_VALIDADO, "Visor y RUC de la empresa corroborados")
                    notificaciones = recuperar_bandeja(frame, 2, comprobar=comprobar, informar=informar)
                    completar(EtapaBuzon.NOTIFICACIONES_RECUPERADAS,
                              f"Notificaciones recuperadas: {len(notificaciones.registros)}")
                    mensajes = recuperar_bandeja(frame, 1, comprobar=comprobar, informar=informar)
                    identidad.verificar(identidad_menu)
                    comprobar()
                finally:
                    context.close()
            finally:
                navegador_sol.close()
        # 100% solo después de las dos bandejas completas y del cierre
        # del contexto temporal. No queda una sesión SOL persistente.
        completar(EtapaBuzon.MENSAJES_RECUPERADOS, f"Mensajes recuperados: {len(mensajes.registros)}")
        return ResultadoBuzon(empresa_id, ruc, notificaciones, mensajes)
    except BuzonCancelado:
        if not progreso.terminado:
            progreso.fallar()
        raise
    except MotorBuzonError:
        if not progreso.terminado:
            progreso.fallar()
        raise
    except lab.BuzonLabError as error:
        if not progreso.terminado:
            progreso.fallar()
        # Los mensajes de esta clase se definen localmente, sin datos del portal.
        raise MotorBuzonError(f"{error}", progreso.completadas) from None
    except Exception as error:
        if not progreso.terminado:
            progreso.fallar()
        categoria = lab.categoria_error_navegador(error)
        # El evento Abriendo menú SOL se emite ANTES de buscar/llenar el
        # formulario. Solo el reset en ese punto permite devolver la
        # entrega no usada a la UI para una segunda prueba explícita.
        # Nunca se conserva después de llenar/enviar credenciales.
        reset_inicial = (categoria == "ERR_CONNECTION_RESET"
                         and progreso.completadas == 1
                         and etapa_actual == "Abriendo menú SOL")
        recuperar_sin_envio = bool(reset_inicial and conservar_reset_inicial
                                  and not visible and not cancelado())
        if reset_inicial:
            raise MotorBuzonError(
                "Se interrumpió la conexión de red al abrir el portal SOL "
                "(ERR_CONNECTION_RESET), antes de enviar las credenciales del Buzón. "
                "No implica que la clave SOL sea incorrecta. La causa de red no está confirmada.",
                progreso.completadas, reintento_visible=recuperar_sin_envio,
            ) from None
        raise MotorBuzonError(f"No se completó la conexión al Buzón. {categoria}. "
                              f"Última etapa: {etapa_actual}.", progreso.completadas) from None
    finally:
        if not recuperar_sin_envio:
            credenciales.invalidar()
