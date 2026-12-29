from dataclasses import dataclass
import logging
import re
from threading import Lock
from time import monotonic
from typing import Literal
from uuid import UUID

import requests
from sqlalchemy.orm import Session

from backend.app.core.secret_encryption import decrypt_secret, SecretEncryptionError
from backend.app.models.empresa import Empresa
from backend.app.models.empresa_sunat import EmpresaSunat
from backend.app.repositories.empresa_sunat_repository import (
    EmpresaSunatRepository,
)


SunatServiceName = Literal["sire", "gre", "consulta_cpe"]

logger = logging.getLogger(__name__)

SUNAT_TOKEN_URL = "https://api-seguridad.sunat.gob.pe/v1"
TOKEN_CONFIG = {
    "sire": {
        "path": "clientessol",
        "grant_type": "password",
        "scope": "https://api-sire.sunat.gob.pe",
        "requires_sol": True,
    },
    "gre": {
        "path": "clientessol",
        "grant_type": "password",
        "scope": "https://api-cpe.sunat.gob.pe",
        "requires_sol": True,
    },
    "consulta_cpe": {
        "path": "clientesextranet",
        "grant_type": "client_credentials",
        "scope": "https://api.sunat.gob.pe/v1/contribuyente/contribuyentes",
        "requires_sol": False,
    },
}


class SunatOAuthError(RuntimeError):
    def __init__(self, message: str, status_code: int = 502):
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True)
class SunatToken:
    access_token: str
    token_type: str
    expires_in: int


@dataclass(frozen=True)
class CachedToken:
    token: SunatToken
    expires_at: float


_TOKEN_CACHE: dict[tuple[int, str, str], CachedToken] = {}
_TOKEN_CACHE_LOCK = Lock()
_CACHE_SAFETY_SECONDS = 60


class SunatOAuthService:
    """Autenticación OAuth de SUNAT. Los tokens viven solo en memoria."""

    def __init__(self, db: Session):
        self.db = db
        self.repository = EmpresaSunatRepository(db)

    def obtener_token(
        self,
        empresa_id: int,
        servicio: SunatServiceName,
        force_refresh: bool = False,
    ) -> SunatToken:
        token_config = TOKEN_CONFIG.get(servicio)
        if token_config is None:
            raise ValueError("El servicio SUNAT solicitado no está soportado.")

        empresa, config = self._obtener_empresa_y_configuracion(empresa_id)
        cache_key = (empresa_id, servicio, config.client_id)
        if not force_refresh:
            cached = self._get_cached_token(cache_key)
            if cached is not None:
                return cached

        client_secret = decrypt_secret(config.client_secret_cifrado)
        payload = self._crear_payload(
            empresa=empresa,
            servicio=servicio,
            client_id=config.client_id,
            client_secret=client_secret,
            usuario_sol=(
                decrypt_secret(config.usuario_sol_cifrado)
                if token_config["requires_sol"] else None
            ),
            clave_sol=(
                decrypt_secret(config.clave_sol_cifrada)
                if token_config["requires_sol"] else None
            ),
        )
        token = self._solicitar_token(
            servicio=servicio,
            client_id=config.client_id,
            payload=payload,
            secrets_to_redact=(
                client_secret,
                payload.get("username", ""),
                payload.get("password", ""),
            ),
        )

        cache_lifetime = max(1, token.expires_in - _CACHE_SAFETY_SECONDS)
        with _TOKEN_CACHE_LOCK:
            _TOKEN_CACHE[cache_key] = CachedToken(
                token=token,
                expires_at=monotonic() + cache_lifetime,
            )
        return token

    def probar_credenciales(
        self,
        empresa_id: int,
        servicio: SunatServiceName,
        usuario_sol: str,
        clave_sol: str,
        client_secret: str | None = None,
    ) -> SunatToken:
        """Prueba SOL ingresado con el secreto guardado, salvo reemplazo explícito."""
        token_config = TOKEN_CONFIG.get(servicio)
        if token_config is None:
            raise ValueError("El servicio SUNAT solicitado no está soportado.")

        empresa, config = self._obtener_empresa_y_configuracion(empresa_id)
        if client_secret is None:
            try:
                client_secret = decrypt_secret(config.client_secret_cifrado)
            except SecretEncryptionError as exc:
                raise SunatOAuthError(
                    "No se pudo recuperar el Client Secret guardado. Verifica la clave de cifrado "
                    "o actualiza la configuración SUNAT.", status_code=400
                ) from exc
        payload = self._crear_payload(
            empresa=empresa,
            servicio=servicio,
            client_id=config.client_id,
            client_secret=client_secret,
            usuario_sol=usuario_sol if token_config["requires_sol"] else None,
            clave_sol=clave_sol if token_config["requires_sol"] else None,
        )
        return self._solicitar_token(
            servicio=servicio,
            client_id=config.client_id,
            payload=payload,
            secrets_to_redact=(
                client_secret,
                usuario_sol,
                clave_sol,
                payload.get("username", ""),
                payload.get("password", ""),
            ),
        )

    def _obtener_empresa_y_configuracion(
        self, empresa_id: int
    ) -> tuple[Empresa, EmpresaSunat]:
        empresa = self.db.get(Empresa, empresa_id)
        if empresa is None:
            raise LookupError("No se encontró la empresa solicitada.")
        if not empresa.activo:
            raise ValueError("La empresa está inactiva.")

        config: EmpresaSunat | None = self.repository.get_by_empresa_id(
            empresa_id
        )
        if config is None or not config.activo:
            raise LookupError(
                "La empresa no tiene una configuración SUNAT activa."
            )
        if config.ambiente != "produccion":
            raise ValueError(
                "La API REST configurada utiliza el ambiente de producción. "
                "No se puede validar una conexión Beta con estos endpoints."
            )
        missing_credentials = [
            name
            for name, value in (
                ("Client ID", config.client_id),
                ("Client Secret", config.client_secret_cifrado),
            )
            if not value or not value.strip()
        ]
        if missing_credentials:
            raise ValueError(
                "Faltan credenciales SUNAT guardadas: "
                + ", ".join(missing_credentials)
                + ". Actualiza la configuración antes de conectar."
            )
        return empresa, config

    @staticmethod
    def _crear_payload(
        empresa: Empresa,
        servicio: SunatServiceName,
        client_id: str,
        client_secret: str,
        usuario_sol: str | None,
        clave_sol: str | None,
    ) -> dict[str, str]:
        token_config = TOKEN_CONFIG[servicio]
        ruc = str(empresa.ruc or "").strip()
        if not re.fullmatch(r"\d{11}", ruc):
            raise ValueError("El RUC de la empresa debe contener exactamente 11 dígitos.")
        try:
            UUID(client_id)
        except (ValueError, TypeError, AttributeError) as error:
            raise ValueError("El Client ID SUNAT no tiene un formato UUID válido.") from error
        if not client_secret or not client_secret.strip():
            raise ValueError("El Client Secret SUNAT es obligatorio.")
        payload = {
            "grant_type": token_config["grant_type"],
            "scope": token_config["scope"],
            "client_id": client_id,
            "client_secret": client_secret,
        }
        if token_config["requires_sol"]:
            usuario_normalizado = (usuario_sol or "").strip()
            if not usuario_normalizado or any(c.isspace() for c in usuario_normalizado):
                raise ValueError("El Usuario SOL es obligatorio y no debe contener espacios.")
            if not clave_sol or not clave_sol.strip():
                raise ValueError("La Clave SOL es obligatoria.")
            payload["username"] = f"{ruc}{usuario_normalizado}"
            payload["password"] = clave_sol
        return payload

    @staticmethod
    def _solicitar_token(
        servicio: SunatServiceName,
        client_id: str,
        payload: dict[str, str],
        secrets_to_redact: tuple[str, ...],
    ) -> SunatToken:
        token_config = TOKEN_CONFIG[servicio]
        token_url = (
            f"{SUNAT_TOKEN_URL}/{token_config['path']}/"
            f"{client_id}/oauth2/token/"
        )
        # Diagnóstico temporal: nunca registrar credenciales SOL, secretos ni tokens.
        username = payload.get("username")
        logger.warning(
            "SUNAT OAuth request: servicio=%s, endpoint=%s, client_id=%s, "
            "grant_type=%s, scope=%s, username_presente=%s, "
            "username_longitud=%s, username_sin_espacios=%s, campos=%s",
            servicio,
            token_url,
            client_id,
            payload.get("grant_type"),
            payload.get("scope"),
            username is not None,
            len(username) if username is not None else 0,
            not any(character.isspace() for character in username)
            if username is not None else True,
            ",".join(sorted(payload.keys())),
        )
        try:
            response = requests.post(
                token_url,
                data=payload,
                headers={
                    "Content-Type": "application/x-www-form-urlencoded",
                    "Accept": "application/json",
                },
                timeout=(5, 20),
            )
        except requests.RequestException as error:
            raise SunatOAuthError(
                "No fue posible comunicarse con el servicio de autenticación "
                "de SUNAT. Verifica tu conexión a Internet e inténtalo "
                "nuevamente.",
                status_code=502,
            ) from error

        if response.status_code != 200:
            logger.warning(
                "SUNAT OAuth response: servicio=%s, HTTP=%s",
                servicio,
                response.status_code,
            )
            if response.status_code in (400, 401, 403):
                message = SunatOAuthService._mensaje_error_oauth(
                    response, secrets_to_redact
                )
                status_code = 401
            else:
                message = (
                    "El servicio de autenticación de SUNAT respondió con un "
                    "error. Inténtalo nuevamente más tarde."
                )
                status_code = 502
            raise SunatOAuthError(message, status_code=status_code)

        try:
            data = response.json()
            access_token = data["access_token"]
            expires_in = int(data["expires_in"])
            token_type = data.get("token_type", "Bearer")
            if not access_token or expires_in <= 0:
                raise ValueError("Respuesta OAuth incompleta.")
        except (ValueError, TypeError, KeyError) as error:
            raise SunatOAuthError(
                "SUNAT respondió correctamente, pero el formato del token "
                "no es válido.",
                status_code=502,
            ) from error

        return SunatToken(
            access_token=access_token,
            token_type=token_type,
            expires_in=expires_in,
        )

    @staticmethod
    def _mensaje_error_oauth(
        response: requests.Response,
        secrets_to_redact: tuple[str, ...],
    ) -> str:
        try:
            data = response.json()
        except (ValueError, TypeError):
            data = {}

        error_code = data.get("error") if isinstance(data, dict) else None
        description = (
            data.get("error_description")
            if isinstance(data, dict) else None
        )

        if isinstance(description, str):
            for secret in secrets_to_redact:
                if secret:
                    description = description.replace(secret, "[oculto]")
            description = re.sub(r"\s+", " ", description)
            description = "".join(
                character for character in description
                if character.isprintable()
            )[:240]

        details = []
        if isinstance(error_code, str) and re.fullmatch(
            r"[A-Za-z0-9_.-]{1,80}", error_code
        ):
            details.append(f"código: {error_code}")
        if description:
            details.append(f"detalle: {description}")

        message = (
            "SUNAT rechazó la autenticación. Verifica el Client ID, "
            "Client Secret, las credenciales SOL y los permisos de la "
            "aplicación para el servicio solicitado."
        )
        if details:
            message = f"{message} ({'; '.join(details)})."
        return message

    @staticmethod
    def invalidar_tokens_empresa(empresa_id: int):
        """No reutilizar tokens de una sesión/configuración anterior."""
        with _TOKEN_CACHE_LOCK:
            for key in tuple(_TOKEN_CACHE):
                if key[0] == empresa_id:
                    _TOKEN_CACHE.pop(key, None)

    @staticmethod
    def _get_cached_token(
        cache_key: tuple[int, str, str],
    ) -> SunatToken | None:
        with _TOKEN_CACHE_LOCK:
            cached = _TOKEN_CACHE.get(cache_key)
            if cached is None:
                return None
            if monotonic() >= cached.expires_at:
                _TOKEN_CACHE.pop(cache_key, None)
                return None
            return cached.token
