"""Adaptador de transporte TUS para validación aislada contra el contrato SUNAT.

Los envíos reales están prohibidos. El algoritmo de transporte queda únicamente
en los tests con un cliente simulado.
"""
from base64 import b64encode
from urllib.parse import urljoin, urlsplit
import re

from backend.app.services.sire_conciliacion_service import BASE, LIBROS, validar_periodo
from backend.app.services.sunat_api_service import SunatApiError

URL = f"{BASE}/rvierce/receptorpropuesta/web/propuesta/upload"
PROCESOS = {
    ("rvie", "COMPLEMENTAR"): "1", ("rvie", "REEMPLAZAR"): "3",
    ("rce", "COMPLEMENTAR"): "1", ("rce", "REEMPLAZAR"): "61",
}
CHUNK = 1024 * 1024


def metadata(ruc, libro, periodo, accion, nombre):
    validar_periodo(periodo)
    if not re.fullmatch(r"[0-9]{11}", ruc) or (libro, accion) not in PROCESOS:
        raise ValueError("Contexto de carga inválido.")
    if not isinstance(nombre, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,120}\.zip", nombre):
        raise ValueError("Nombre de archivo ZIP no reconocido.")
    if ruc not in nombre or periodo not in nombre:
        raise ValueError("El nombre no incluye el RUC y período seleccionados.")
    campos = {"filename": nombre, "filetype": "application/zip", "numRuc": ruc,
              "perTributario": periodo, "codOrigenEnvio": "2", "codProceso": PROCESOS[libro, accion],
              "codTipoCorrelativo": "01", "nomArchivoImportacion": nombre, "codLibro": LIBROS[libro]}
    return ",".join(f"{k} {b64encode(v.encode('ascii')).decode('ascii')}" for k, v in campos.items())


def validar_location(location):
    if not isinstance(location, str) or not location:
        raise SunatApiError("SUNAT no devolvió la ubicación TUS.")
    url = urljoin(URL + "/", location)
    parts = urlsplit(url)
    if (parts.scheme != "https" or parts.netloc != "api-sire.sunat.gob.pe" or parts.fragment
            or not parts.path.startswith(urlsplit(URL).path + "/")
            or ".." in parts.path or "%" in parts.path or "\\" in parts.path
            or parts.path == urlsplit(URL).path + "/"):
        raise SunatApiError("La ubicación de carga TUS no corresponde al servicio oficial.")
    return url


def cargar_zip_propuesta(token, ruc, libro, periodo, accion, nombre, contenido, *, http=None):
    """Bloqueo independiente del servicio, incluso con un transporte explícito."""
    raise SunatApiError("Carga real TUS bloqueada. Solo consulta y preparación SIRE.", 403)
