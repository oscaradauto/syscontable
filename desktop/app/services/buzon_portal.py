"""Políticas de acceso al portal oficial del Buzón SOL.

No contiene credenciales reales, endpoints privados ni solicitudes de API.
El formulario web lo proporciona SUNAT y el usuario confirma el inicio de sesión.
"""
import json
import re
from urllib.parse import parse_qs, urlsplit

BUZON_SOL_URL = "https://e-menu.sunat.gob.pe/cl-ti-itmenu/MenuInternet.htm?exe=buzon"
BUZON_AYUDA_URL = "https://buzon.sunat.gob.pe/"
# URL pública de login enlazada por https://buzon.sunat.gob.pe/.
LOGIN_ORIGIN = "https://api-seguridad.sunat.gob.pe"
LOGIN_PATH = "/v1/clientessol/4f3b88b3-d9d6-402a-b85d-6a0bc857746a/oauth2/loginMenuSol"
LOGIN_RETURN_URL = "https://e-menu.sunat.gob.pe/cl-ti-itmenu/AutenticaMenuInternet.htm"


def is_sunat_https(url: str) -> bool:
    try:
        parsed = urlsplit(url)
        host = parsed.hostname or ""
        return (
            parsed.scheme == "https"
            and (host == "sunat.gob.pe" or host.endswith(".sunat.gob.pe"))
            and parsed.port in (None, 443)
            and parsed.username is None
            and parsed.password is None
        )
    except (ValueError, TypeError):
        return False


def is_login_url(url: str) -> bool:
    if not is_sunat_https(url):
        return False
    try:
        parsed = urlsplit(url)
        return (
            parsed.hostname == "api-seguridad.sunat.gob.pe"
            and parsed.path == LOGIN_PATH
            and not parsed.fragment
            and parse_qs(parsed.query).get("originalUrl") == [LOGIN_RETURN_URL]
        )
    except (ValueError, TypeError):
        return False


def allowed_subresource(url: str) -> bool:
    # blob: solo si su origen pertenece a SUNAT; data: no tiene destino de red.
    return (
        is_sunat_https(url) or url == "about:blank"
        or url.startswith("data:")
        or (url.startswith("blob:") and is_sunat_https(url[5:]))
    )


def login_script(ruc: str, usuario: str, clave: str) -> str:
    """Rellena únicamente los controles visibles reconocidos del login oficial.

    No ejecuta submit, click, fetch ni llamadas al backend. La URL se comprueba
    también dentro del documento, evitando una carrera durante la navegación.
    Los valores se serializan como JSON, nunca como código interpolado sin escape.
    """
    if not re.fullmatch(r"[0-9]{11}", ruc) or not usuario.strip() or not clave.strip():
        raise ValueError("Credenciales SOL no disponibles.")
    values = json.dumps([ruc, usuario, clave], ensure_ascii=True)
    guard = (
        f"location.origin !== {json.dumps(LOGIN_ORIGIN)} || "
        f"location.pathname !== {json.dumps(LOGIN_PATH)} || "
        f"new URLSearchParams(location.search).getAll('originalUrl').length !== 1 || "
        f"new URLSearchParams(location.search).get('originalUrl') !== {json.dumps(LOGIN_RETURN_URL)}"
    )
    # Los campos RUC, Usuario y Contraseña aparecen en el formulario público.
    # Solo se elige un control por cada etiqueta semántica; si SUNAT lo cambia,
    # falta un campo o hay ambigüedad, no se modifica ningún control.
    return (
        "(() => {"
        f"if (window.top !== window || {guard}) return 'origen';\n"
        r"""
        const norm = s => String(s || '').normalize('NFD')
            .replace(/[\u0300-\u036f]/g, '').toLowerCase().trim();
        const visible = el => !el.disabled && !el.readOnly &&
            el.getClientRects().length > 0 &&
            getComputedStyle(el).visibility === 'visible' &&
            el.type !== 'hidden';
        const descriptors = el => [
            el.getAttribute('placeholder'), el.getAttribute('aria-label'),
            el.getAttribute('name'), el.id,
            ...Array.from(el.labels || [], label => label.textContent)
        ].map(norm);
        const fields = Array.from(document.querySelectorAll('input')).filter(visible);
        const pick = (names, types) => {
            const candidates = fields.filter(el => types.includes(el.type) &&
                descriptors(el).some(label => names.includes(label)));
            return candidates.length === 1 ? candidates[0] : null;
        };
        const ruc = pick(['ruc', 'numero de ruc', 'número de ruc', 'ingresa tu ruc',
                          'txtruc', 'numruc'], ['text', 'number', 'tel']);
        const usr = pick(['usuario', 'usuario sol', 'ingresa tu usuario',
                          'txtusuario', 'codusuario'], ['text']);
        const pwd = pick(['contrasena', 'clave sol', 'clave', 'ingresa tu contrasena',
                          'txtcontrasena', 'txtclave', 'password'], ['password']);
        if (!ruc || !usr || !pwd || new Set([ruc, usr, pwd]).size !== 3 ||
            [ruc, usr, pwd].some(el => el.value.length !== 0) ||
            ruc.form !== usr.form || usr.form !== pwd.form) return 'formulario';
        if (pwd.form) {
            const action = new URL(pwd.form.action, location.href);
            if (action.protocol !== 'https:' ||
                action.hostname !== 'api-seguridad.sunat.gob.pe' ||
                action.port && action.port !== '443' ||
                action.username || action.password ||
                pwd.form.method.toLowerCase() !== 'post') return 'formulario';
        }
        const remember = Array.from(document.querySelectorAll('input[type=checkbox]'))
            .filter(el => descriptors(el).some(label => label.includes('recuerdame')));
        if (remember.some(el => el.checked)) return 'formulario';
        const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
        """
        f"const values = {values};\n"
        r"""
        [ruc, usr, pwd].forEach((el, index) => {
            setter.call(el, values[index]);
            el.dispatchEvent(new Event('input', {bubbles: true}));
            el.dispatchEvent(new Event('change', {bubbles: true}));
        });
        return 'completado';
        })()
        """
    )
