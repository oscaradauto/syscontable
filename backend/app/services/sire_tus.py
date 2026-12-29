"""Adaptador de transporte TUS para validación aislada contra el contrato SUNAT.

El servicio de operaciones solo permite invocarlo con revisión y manifiesto
vigentes, confirmación explícita y ambas banderas de envío habilitadas.
El adaptador no valida el contenido fiscal ni efectúa reintentos de escritura.
"""
from base64 import b64encode
from io import BytesIO
from urllib.parse import urljoin, urlsplit
from zipfile import is_zipfile
import re

import requests
from backend.app.services.sire_conciliacion_service import BASE, LIBROS, MAX_ARCHIVO, validar_periodo, validar_ticket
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


def cargar_zip_propuesta(token, ruc, libro, periodo, accion, nombre, contenido, *, http=requests):
    """TUS 1.0: crear, verificar offset y enviar bloques; exigir ticket final.

    No invocar desde la UI/API sin validación tributaria y auditoría previas.
    Si se pierde la respuesta, no repetir. El llamador debe registrar el
    resultado incierto y verificar en SUNAT.
    """
    if not contenido or len(contenido) > MAX_ARCHIVO or not is_zipfile(BytesIO(contenido)):
        raise ValueError("El contenido debe ser un ZIP válido de hasta 20 MB.")
    meta = metadata(ruc, libro, periodo, accion, nombre)
    common = {"Authorization": f"Bearer {token}", "Tus-Resumable": "1.0.0"}
    try:
        response = http.post(URL, headers=dict(common, **{"Upload-Length": str(len(contenido)),
            "Upload-Metadata": meta, "Content-Type": "application/x-www-form-urlencoded"}),
            timeout=(5, 30), allow_redirects=False)
        if response.status_code != 201:
            raise SunatApiError(f"No se confirmó la creación TUS (HTTP {response.status_code}).")
        location = validar_location(response.headers.get("Location"))
        offset = 0
        while offset < len(contenido):
            chunk = contenido[offset:offset + CHUNK]
            response = http.patch(location, headers=dict(common, **{
                "Content-Type": "application/offset+octet-stream", "Upload-Offset": str(offset)}),
                data=chunk, timeout=(5, 60), allow_redirects=False)
            if response.status_code not in (200, 204):
                raise SunatApiError(f"No se confirmó el bloque TUS (HTTP {response.status_code}).")
            offset += len(chunk)
            if response.headers.get("Upload-Offset") != str(offset):
                raise SunatApiError("El desplazamiento TUS no coincide. No se repetirá la carga.")
        try:
            return validar_ticket(str(response.json()["numTicket"]))
        except (ValueError, TypeError, KeyError) as exc:
            raise SunatApiError("No se confirmó un ticket al finalizar TUS; verificar en SUNAT.") from exc
    except requests.RequestException as exc:
        raise SunatApiError("Resultado incierto de la carga TUS; no repetir automáticamente.") from exc
