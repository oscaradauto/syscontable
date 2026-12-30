"""Credencial interna del escritorio y la API, independiente de SUNAT/MySQL.

Ambos procesos se ejecutan bajo la misma cuenta del sistema operativo.
El archivo se guarda en el perfil del usuario, nunca junto al repositorio.
"""
import hmac
import os
import re
import secrets
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

KEY_HEADER = "X-Syscontable-Key"
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})
_KEY_FORMAT = re.compile(r"[0-9a-f]{64}")


def key_path() -> Path:
    if os.name == "nt":
        root = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    else:
        root = Path.home() / ".local" / "share"
    return root / "Syscontable" / "security" / "local-api.key"


def get_local_api_key(path: Path | None = None) -> str:
    """Create once, atomically, without overwriting another process's key."""
    path = path or key_path()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if not path.exists():
        # The temporary file is private on POSIX; on Windows it inherits the
        # ACL of the user's LocalAppData profile. Publish only a complete key.
        fd, name = tempfile.mkstemp(prefix=".local-api-", dir=path.parent)
        temp = Path(name)
        try:
            with os.fdopen(fd, "w", encoding="ascii") as output:
                output.write(secrets.token_hex(32))
                output.flush()
                os.fsync(output.fileno())
            try:
                os.link(temp, path)
            except FileExistsError:
                pass  # Another local process created its key first.
        finally:
            temp.unlink(missing_ok=True)
    if path.is_symlink() or not path.is_file():
        raise OSError("Archivo de seguridad local no válido.")
    if os.name != "nt" and path.stat().st_mode & 0o077:
        raise OSError("El archivo de seguridad local no tiene permisos privados.")
    with path.open(encoding="ascii") as source:
        key = source.read(65)
    if not _KEY_FORMAT.fullmatch(key):
        raise ValueError("Credencial interna de API no válida.")
    return key


def valid_local_key(provided: str, expected: str) -> bool:
    return bool(_KEY_FORMAT.fullmatch(provided) and hmac.compare_digest(provided, expected))


def local_host_header(host: str) -> bool:
    try:
        # Only explicit loopback names/addresses, optionally with a valid port.
        if not re.fullmatch(r"(?:127\.0\.0\.1|localhost|\[::1\])(?::[0-9]{1,5})?", host, re.IGNORECASE):
            return False
        parsed = urlsplit("http://" + host)
        return parsed.port is None or 0 < parsed.port <= 65535
    except ValueError:
        return False


def local_api_url(url: str) -> str:
    """Avoid sending the local key or accounting credentials off-machine."""
    parsed = urlsplit(url)
    if (not local_host_header(parsed.netloc) or parsed.scheme != "http" or parsed.hostname not in LOOPBACK_HOSTS
            or parsed.username is not None or parsed.password is not None
            or parsed.path not in ("", "/") or parsed.query or parsed.fragment
            or parsed.port is None):
        raise ValueError("La API de Syscontable debe usar una dirección HTTP local con puerto.")
    return url.rstrip("/")
