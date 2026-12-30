"""Contrato provisional observado en la bandeja web SOL, no una API pública.

Solo listado, dentro de la sesión web que el usuario abrió. No se utiliza
obtenerDetalleNotiMen: consultar el detalle puede cambiar el estado de lectura.
"""
import json
import re
from dataclasses import dataclass
from urllib.parse import urlencode, urlsplit

ORIGIN = "https://ww1.sunat.gob.pe"
APP_PATH = "/ol-ti-itvisornoti/"
LIST_PATH = APP_PATH + "visor/listNotiMenPag"
MAX_BYTES = 512 * 1024
MAX_PAGE = 100_000
MAX_ROWS = 100


class InboxError(ValueError):
    pass


@dataclass(frozen=True)
class InboxRow:
    codigo: str
    asunto: str
    fecha: str
    adjuntos: int


@dataclass(frozen=True)
class InboxPage:
    rows: tuple[InboxRow, ...]
    records: int
    pages: int


def is_inbox_frame(url):
    try:
        p = urlsplit(url)
        return (p.scheme == "https" and p.netloc == "ww1.sunat.gob.pe"
                and p.path.startswith(APP_PATH))
    except (TypeError, ValueError):
        return False


def list_path(tipo, page, subject=""):
    if type(tipo) is not int or tipo not in (1, 2):
        raise InboxError("Tipo de bandeja inválido.")
    if type(page) is not int or not 1 <= page <= MAX_PAGE:
        raise InboxError("Página inválida.")
    if not isinstance(subject, str) or len(subject) > 200:
        raise InboxError("El asunto admite hasta 200 caracteres.")
    return LIST_PATH + "?" + urlencode({
        "tipoMsj": tipo, "codCarpeta": "00", "codEtiqueta": "",
        "page": page, "des_asunto": subject.strip(), "codMensaje": "",
        "tipoOrden": "NADA",
    })


def parse_page(raw, page, expected_ruc):
    """Solo acepta el esquema conocido y proyecta los campos de la tabla."""
    bad = "SUNAT devolvió una respuesta de bandeja no reconocida."
    if (not isinstance(raw, str) or len(raw) > MAX_BYTES
            or type(page) is not int or not 1 <= page <= MAX_PAGE
            or not re.fullmatch(r"[0-9]{11}", expected_ruc or "")):
        raise InboxError(bad)
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError):
        raise InboxError(bad) from None
    if not isinstance(data, dict):
        raise InboxError(bad)
    # El listado observado no declara RUC; si llega uno, nunca aceptar otro.
    if data.get("codUsuario") is not None and str(data["codUsuario"]) != expected_ruc:
        raise InboxError("La respuesta no pertenece al RUC activo. Cierra el visor.")
    rows, records, pages = data.get("rows"), data.get("records"), data.get("total")
    if (not isinstance(rows, list) or len(rows) > MAX_ROWS
            or type(records) is not int or not 0 <= records <= MAX_PAGE * MAX_ROWS
            or type(pages) is not int or not 0 <= pages <= MAX_PAGE
            or len(rows) > records or (records > 0 and (not rows or page > pages))
            or (records == 0 and (rows or pages > 1 or page != 1))):
        raise InboxError(bad)
    result, seen = [], set()
    for row in rows:
        if not isinstance(row, dict):
            raise InboxError(bad)
        code = row.get("codMensaje")
        code = str(code) if type(code) is int else code
        subject = row.get("desAsunto")
        date = row.get("fecPublica") or row.get("fecEnvio")
        attachments = row.get("cantidadArchAdj")
        if (not isinstance(code, str) or not re.fullmatch(r"[0-9]{1,20}", code)
                or code in seen or not isinstance(subject, str) or len(subject) > 4000
                or not isinstance(date, str) or not 1 <= len(date) <= 80
                or type(attachments) is not int or not 0 <= attachments <= 10000):
            raise InboxError(bad)
        seen.add(code)
        result.append(InboxRow(code, subject, date, attachments))
    return InboxPage(tuple(result), records, pages)


def _guard():
    return (
        f"location.origin !== {json.dumps(ORIGIN)} || "
        f"!location.pathname.startsWith({json.dumps(APP_PATH)})"
    )


def _key(ticket):
    if not re.fullmatch(r"[0-9a-f]{32}", ticket):
        raise InboxError("Identificador de consulta inválido.")
    return json.dumps("__syscontable_inbox_" + ticket)


def start_script(ticket, tipo, page, subject):
    """Una única petición GET en el origen del visor, sin exportar cookies.

    Qt no devuelve Promises en runJavaScript. Se guarda el resultado temporal
    en un mundo aislado y se consume una sola vez mediante poll_script.
    """
    path = json.dumps(list_path(tipo, page, subject), ensure_ascii=True)
    return (
        "(() => {"
        f"if ({_guard()}) return 'origen';"
        f"const key = {_key(ticket)}, url = new URL({path}, location.origin);"
        f"if (url.origin !== {json.dumps(ORIGIN)}) return 'origen';"
        f"const limit = {MAX_BYTES};"
        r"""
        url.searchParams.set("_", String(Date.now()));
        const ctl = new AbortController();
        const state = {ctl, result: null};
        globalThis[key] = state;
        const timer = setTimeout(() => ctl.abort(), 12000);
        // Incluso si la app cierra el diálogo antes de recoger el resultado,
        // la referencia se elimina del mundo aislado.
        setTimeout(() => {
            if (globalThis[key] === state) {
                ctl.abort();
                delete globalThis[key];
            }
        }, 20000);
        (async () => {
            try {
                const response = await fetch(url.href, {
                    method: "GET", credentials: "same-origin", redirect: "error",
                    cache: "no-store", signal: ctl.signal,
                    headers: {"Accept": "application/json"}
                });
                if (!response.ok || !response.headers.get("content-type")?.toLowerCase()
                    .includes("application/json") || !response.body) throw Error();
                const reader = response.body.getReader();
                let length = 0;
                const decoder = new TextDecoder("utf-8", {fatal: true});
                let raw = "";
                while (true) {
                    const {done, value} = await reader.read();
                    if (done) break;
                    length += value.byteLength;
                    if (length > limit) {
                        ctl.abort();
                        throw Error();
                    }
                    raw += decoder.decode(value, {stream: true});
                }
                const data = JSON.parse(raw + decoder.decode());
                if (!data || !Array.isArray(data.rows)) throw Error();
                // No transferir cuerpos de mensajes, URLs ni campos ajenos al listado.
                state.result = {ok: true, data: JSON.stringify({
                    codUsuario: data.codUsuario,
                    records: data.records, total: data.total,
                    rows: data.rows.map(row => ({
                        codMensaje: row.codMensaje, desAsunto: row.desAsunto,
                        fecPublica: row.fecPublica, fecEnvio: row.fecEnvio,
                        cantidadArchAdj: row.cantidadArchAdj
                    }))
                })};
            } catch (_) {
                state.result = {ok: false};
            } finally {
                clearTimeout(timer);
            }
        })();
        return 'iniciado';
        })()
        """
    )


def poll_script(ticket):
    return (
        "(() => {"
        f"if ({_guard()}) return 'error';"
        f"const key = {_key(ticket)}, state = globalThis[key];"
        "if (!state) return 'error';"
        "if (!state.result) return 'pendiente';"
        "delete globalThis[key]; "
        "return state.result.ok ? 'ok:' + state.result.data : 'error'; })()"
    )


def cancel_script(ticket):
    return (
        "(() => {"
        f"if ({_guard()}) return;"
        f"const key = {_key(ticket)}, state = globalThis[key];"
        "if (state) { state.ctl.abort(); delete globalThis[key]; } })()"
    )
