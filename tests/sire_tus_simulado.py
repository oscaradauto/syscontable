"""Experimento del contrato TUS exclusivamente con transporte simulado.

No se empaqueta dentro de Syscontable. Nunca inicia comunicaciones reales.
"""
from io import BytesIO
from zipfile import is_zipfile
from unittest.mock import Mock
import requests

from backend.app.services.sire_tus import metadata, validar_location, URL, CHUNK
from backend.app.services.sire_conciliacion_service import MAX_ARCHIVO, validar_ticket
from backend.app.services.sunat_api_service import SunatApiError


def simular_carga_zip(token, ruc, libro, periodo, accion, nombre, contenido, *, http):
    """TUS 1.0: crear, verificar offset y enviar bloques; exigir ticket final.

    No invocar desde la UI/API sin validación tributaria y auditoría previas.
    Si se pierde la respuesta, no repetir. El llamador debe registrar el
    resultado incierto y verificar en SUNAT.
    """
    if not isinstance(http, Mock):
        raise ValueError("Solo se permite un transporte simulado de unittest.mock.")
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
