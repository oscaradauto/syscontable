from cryptography.fernet import Fernet, InvalidToken

from backend.app.core.config import settings


class SecretEncryptionError(RuntimeError):
    """Error controlado al cifrar o descifrar secretos."""


def _fernet() -> Fernet:
    key = settings.SECRET_ENCRYPTION_KEY
    if not key:
        raise SecretEncryptionError(
            "No está configurada SECRET_ENCRYPTION_KEY en el entorno."
        )
    try:
        return Fernet(key.encode("utf-8"))
    except (TypeError, ValueError) as error:
        raise SecretEncryptionError(
            "SECRET_ENCRYPTION_KEY no es una clave Fernet válida."
        ) from error


def validate_encryption_key() -> None:
    """Comprueba que las credenciales podrán cifrarse antes de la autenticación."""
    _fernet()


def encrypt_secret(value: str) -> str:
    if not value:
        raise ValueError("No se puede cifrar un valor vacío.")
    return _fernet().encrypt(value.encode("utf-8")).decode("utf-8")


def decrypt_secret(value: str) -> str:
    try:
        return _fernet().decrypt(value.encode("utf-8")).decode("utf-8")
    except (InvalidToken, UnicodeDecodeError, ValueError) as error:
        raise SecretEncryptionError(
            "No fue posible descifrar la credencial almacenada."
        ) from error
