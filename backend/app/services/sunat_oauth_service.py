from dataclasses import dataclass
from threading import Lock
from time import monotonic
from typing import Literal

import requests
from sqlalchemy.orm import Session

from backend.app.core.secret_encryption import decrypt_secret
from backend.app.models.empresa import Empresa
from backend.app.models.empresa_sunat import EmpresaSunat
from backend.app.repositories.empresa_sunat_repository import (
    EmpresaSunatRepository,
)


SunatServiceName = Literal["sire", "gre", "consulta_cpe"]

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

        cache_key = (empresa_id, servicio, config.client_id)
        if not force_refresh:
            cached = self._get_cached_token(cache_key)
            if cached is not None:
                return cached

        payload = {
            "grant_type": token_config["grant_type"],
            "scope": token_config["scope"],
            "client_id": config.client_id,
            "client_secret": decrypt_secret(config.client_secret_cifrado),
        }

        if token_config["requires_sol"]:
            usuario_sol = decrypt_secret(config.usuario_sol_cifrado)
            clave_sol = decrypt_secret(config.clave_sol_cifrada)
            payload["username"] = f"{empresa.ruc}{usuario_sol}"
            payload["password"] = clave_sol

        token_url = (
            f"{SUNAT_TOKEN_URL}/{token_config['path']}/"
            f"{config.client_id}/oauth2/token/"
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
            if response.status_code in (400, 401, 403):
                message = (
                    "SUNAT rechazó la autenticación. Verifica las credenciales "
                    "y que la aplicación tenga habilitado el permiso para "
                    "este servicio."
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

        token = SunatToken(
            access_token=access_token,
            token_type=token_type,
            expires_in=expires_in,
        )
        cache_lifetime = max(1, expires_in - _CACHE_SAFETY_SECONDS)
        with _TOKEN_CACHE_LOCK:
            _TOKEN_CACHE[cache_key] = CachedToken(
                token=token,
                expires_at=monotonic() + cache_lifetime,
            )
        return token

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
