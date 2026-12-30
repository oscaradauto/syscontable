from typing import Any, Literal
import re

import requests
from sqlalchemy.orm import Session

from backend.app.core.cpe import normalizar_respuesta_cpe
from backend.app.models.empresa import Empresa
from backend.app.services.sunat_oauth_service import (
    SunatOAuthError,
    SunatOAuthService,
)


SUNAT_SIRE_API_URL = "https://api-sire.sunat.gob.pe"
SUNAT_CPE_API_URL = "https://api.sunat.gob.pe"


class SunatApiError(RuntimeError):
    def __init__(self, message: str, status_code: int = 502, error_codes=(), *, upstream_status=None):
        super().__init__(message)
        self.status_code = status_code
        self.error_codes = tuple(error_codes)
        self.upstream_status = upstream_status


# Allow-list de los endpoints de consulta ya usados por SIRE. No se permite
# enviar cuerpos, aceptar propuestas, subir archivos ni presentar libros.
_SIRE_READ_PATHS = (
    r"rvierce/padron/web/omisos/(?:140000|080000)/periodos",
    r"rvie/propuesta/web/propuesta/[0-9]{6}/(?:exportapropuesta|exportarpropuesta)",
    r"rce/propuesta/web/propuesta/[0-9]{6}/exportacioncomprobantepropuesta",
    r"rvierce/gestionlibro/web/registroslibros/descarga",
    r"rce/ajustesposteriores/web/ajustesposteriores/[0-9]{6}/solicitardescarga",
    r"rvierce/gestionprocesosmasivos/web/masivo/(?:consultaestadotickets|archivoreporte)",
)
_SIRE_READ_URL = re.compile(re.escape(SUNAT_SIRE_API_URL + "/v1/contribuyente/migeigv/libros/")
                            + "(?:" + "|".join(_SIRE_READ_PATHS) + ")")


def validar_consulta_sire(method: str, url: str, body=None):
    if method != "GET" or body is not None or not _SIRE_READ_URL.fullmatch(url):
        raise SunatApiError("Operación SIRE bloqueada. Solo se permiten consultas oficiales.", 403)


class SunatApiService:
    """Operaciones REST de consulta contra los servicios oficiales de SUNAT."""

    def __init__(self, db: Session):
        self.db = db
        self.oauth = SunatOAuthService(db)

    def consultar_periodos_sire(
        self,
        empresa_id: int,
        libro: Literal["rvie", "rce"],
    ) -> dict | list:
        empresa = self._obtener_empresa_activa(empresa_id)
        cod_libro = "140000" if libro == "rvie" else "080000"
        token = self.oauth.obtener_token(empresa_id, "sire")
        url = (
            f"{SUNAT_SIRE_API_URL}/v1/contribuyente/migeigv/libros/"
            f"rvierce/padron/web/omisos/{cod_libro}/periodos"
        )
        return self._request_json(
            empresa_id,
            "sire",
            "GET",
            url,
            token.access_token,
        )

    def validar_comprobante(
        self,
        empresa_id: int,
        datos: dict,
    ) -> dict:
        empresa = self._obtener_empresa_activa(empresa_id)
        url = (
            f"{SUNAT_CPE_API_URL}/v1/contribuyente/contribuyentes/"
            f"{empresa.ruc}/validarcomprobante"
        )
        payload = dict(datos)
        token = self.oauth.obtener_token(empresa_id, "consulta_cpe")
        return self._request_json(
            empresa_id,
            "consulta_cpe",
            "POST",
            url,
            token.access_token,
            json=payload,
        )

    def _obtener_empresa_activa(self, empresa_id: int) -> Empresa:
        empresa = self.db.get(Empresa, empresa_id)
        if empresa is None:
            raise LookupError("No se encontró la empresa solicitada.")
        if not empresa.activo:
            raise ValueError("La empresa está inactiva.")
        return empresa

    def _request_json(
        self,
        empresa_id: int,
        servicio: Literal["sire", "consulta_cpe"],
        method: str,
        url: str,
        access_token: str,
        *,
        params: dict | None = None,
        json: dict | None = None,
    ) -> dict | list:
        if servicio == "sire":
            validar_consulta_sire(method, url, json)
        elif (servicio != "consulta_cpe" or method != "POST" or not re.fullmatch(
                re.escape(SUNAT_CPE_API_URL + "/v1/contribuyente/contribuyentes/")
                + r"[0-9]{11}/validarcomprobante", url)):
            raise SunatApiError("Operación SUNAT no autorizada.", 403)
        # Reintenta una sola vez ante token vencido o revocado.
        for attempt in range(2):
            token_value = access_token
            if attempt == 1:
                try:
                    token_value = self.oauth.obtener_token(
                        empresa_id,
                        servicio,
                        force_refresh=True,
                    ).access_token
                except (AttributeError, SunatOAuthError) as error:
                    raise SunatApiError(
                        "No fue posible renovar la autenticación con SUNAT."
                    ) from error
            try:
                response = requests.request(
                    method,
                    url,
                    headers={
                        "Authorization": f"Bearer {token_value}",
                        "Accept": "application/json",
                        "Content-Type": "application/json",
                    },
                    params=params,
                    json=json,
                    timeout=(5, 30),
                    allow_redirects=False,
                )
            except requests.RequestException as error:
                raise SunatApiError(
                    "No fue posible comunicarse con SUNAT. Verifica tu conexión "
                    "a Internet e inténtalo nuevamente."
                ) from error

            if response.status_code == 401 and attempt == 0:
                continue
            if not 200 <= response.status_code < 300:
                detail = ""
                codes = []
                try:
                    body = response.json()
                    detail = body.get("msg") or body.get("message") or ""
                    errors = body.get("errors", [])
                    if isinstance(errors, list):
                        if len(errors) > 20:
                            codes.append("desconocido")
                        for entry in errors[:20]:
                            code = str(entry.get("cod", "")) if isinstance(entry, dict) else ""
                            codes.append(code if code.isdigit() else "desconocido")
                        if errors and isinstance(errors[0], dict) and isinstance(errors[0].get("msg"), str):
                            detail = errors[0]["msg"]
                except (ValueError, AttributeError):
                    pass
                upstream = response.status_code
                message = f"SUNAT rechazó la consulta (HTTP {upstream})."
                known_codes = [code for code in codes if code != "desconocido"]
                if known_codes:
                    message += f" Códigos SUNAT: {', '.join(dict.fromkeys(known_codes))}."
                if isinstance(detail, str) and detail:
                    # No incluir el cuerpo bruto (HTML, trazas o cabeceras);
                    # tampoco devolver el token si aparece en el mensaje.
                    safe_detail = " ".join(detail.replace(token_value, "[oculto]").split())[:400]
                    message += f" {safe_detail}"
                elif upstream == 404:
                    message += " La operación o el recurso no está disponible en SUNAT."
                elif upstream in (401, 403):
                    message += " Verifica la sesión y los permisos del servicio SIRE/CPE."
                elif upstream >= 500:
                    message += " SUNAT no pudo procesar la solicitud; vuelve a intentarlo."
                elif upstream == 429:
                    message += " Demasiadas solicitudes; espera antes de reintentar."
                status_code = 400 if response.status_code in (400, 422) else (
                    401 if response.status_code in (401, 403) else 502
                )
                raise SunatApiError(message, status_code, codes, upstream_status=upstream)

            try:
                result = response.json()
            except ValueError as error:
                raise SunatApiError(
                    "SUNAT respondió con un formato JSON no válido."
                ) from error
            if servicio == "consulta_cpe":
                try:
                    return normalizar_respuesta_cpe(result, token_value)
                except ValueError as error:
                    raise SunatApiError(str(error)) from error
            if isinstance(result, (dict, list)):
                return result
            raise SunatApiError(
                "SUNAT respondió con un JSON cuyo contenido no es un objeto ni una lista."
            )

        raise SunatApiError("SUNAT no autorizó la consulta después de renovar el token.", 401)
