"""Archivo local TSV de credenciales SUNAT elegido explícitamente por el usuario.

No se guarda la ruta en configuración, no se registran valores y no se envía
el archivo al backend. El formato solicitado es texto sin cifrar.
"""
from dataclasses import dataclass
import os
from pathlib import Path
import re
import tempfile
from uuid import UUID


class CredentialFileError(ValueError):
    """Mensajes seguros para el usuario (sin valores del archivo)."""


_MAX_BYTES = 1024 * 1024
_HEADERS = ("RUC", "USUARIO", "CLAVE_SOL", "CLIENT_ID", "CLIENT_SECRET")
_HEADER_ALIASES = {"USUARIO_SOL": "USUARIO", "CLAVE": "CLAVE_SOL"}


@dataclass(frozen=True, repr=False)
class Credentials:
    ruc: str
    usuario_sol: str
    clave_sol: str
    client_id: str
    client_secret: str

    def __post_init__(self):
        values = (self.ruc, self.usuario_sol, self.clave_sol, self.client_id, self.client_secret)
        if any(not isinstance(v, str) or not v.strip() or
               any(ord(c) < 32 or ord(c) == 127 or c in "\x85\u2028\u2029" for c in v) for v in values):
            raise CredentialFileError("Las credenciales deben estar completas y no contener tabulaciones ni saltos de línea.")
        if not re.fullmatch(r"[0-9]{11}", self.ruc):
            raise CredentialFileError("El RUC del archivo debe contener exactamente 11 dígitos.")
        if any(c.isspace() for c in self.usuario_sol):
            raise CredentialFileError("El Usuario SOL no debe contener espacios.")
        try:
            if str(UUID(self.client_id)) != self.client_id.lower():
                raise ValueError
        except (ValueError, AttributeError):
            raise CredentialFileError("El Client ID del archivo no tiene formato UUID válido.") from None

    def as_line(self):
        return "\t".join((self.ruc, self.usuario_sol, self.clave_sol, self.client_id, self.client_secret))


@dataclass(repr=False)
class _Document:
    raw: bytes
    lines: list[str]
    records: dict[str, tuple[int, Credentials]]
    encoding: str
    newline: str


def _read_bytes(path: Path):
    try:
        if path.is_symlink() or not path.is_file():
            raise CredentialFileError("Selecciona un archivo local de credenciales válido.")
        with path.open("rb") as source:
            raw = source.read(_MAX_BYTES + 1)
    except OSError:
        raise CredentialFileError("No se pudo leer el archivo de credenciales.") from None
    if len(raw) > _MAX_BYTES:
        raise CredentialFileError("El archivo supera el límite de 1 MB.")
    return raw


def _read_document(path: Path):
    raw = _read_bytes(path)
    encoding = "utf-8-sig" if raw.startswith(b"\xef\xbb\xbf") else "utf-8"
    try:
        content = raw.decode(encoding)
    except UnicodeDecodeError:
        raise CredentialFileError("El archivo debe estar guardado en formato UTF-8.") from None
    lines = content.splitlines(keepends=True)
    lines_nonempty = [i for i, line in enumerate(lines) if line.strip()]
    if not lines_nonempty:
        raise CredentialFileError("El archivo está vacío o no tiene encabezados.")
    header_index = lines_nonempty[0]
    # El archivo original tiene tabulaciones adicionales para alinear
    # visualmente los títulos; los datos tienen exactamente cinco columnas.
    header = [re.sub(r"\s+", "_", v.strip().upper())
              for v in lines[header_index].rstrip("\r\n").split("\t") if v.strip()]
    header = tuple(_HEADER_ALIASES.get(v, v) for v in header)
    if header != _HEADERS:
        raise CredentialFileError("Encabezados incorrectos. Se esperan RUC, USUARIO, CLAVE_SOL, CLIENT_ID y CLIENT_SECRET.")
    records = {}
    for i in lines_nonempty[1:]:
        fields = lines[i].rstrip("\r\n").split("\t")
        if len(fields) != 5:
            raise CredentialFileError(f"Formato inválido en la línea {i + 1}: se esperan cinco columnas.")
        try:
            item = Credentials(fields[0].strip(), fields[1].strip(), fields[2],
                               fields[3].strip(), fields[4])
        except CredentialFileError as error:
            raise CredentialFileError(f"Línea {i + 1}: {error}") from None
        if item.ruc in records:
            raise CredentialFileError(f"RUC duplicado en la línea {i + 1}. Corrige el archivo antes de usarlo.")
        records[item.ruc] = (i, item)
    return _Document(raw, lines, records, encoding, "\r\n" if "\r\n" in content else "\n")


def find_credentials(path: str | Path, ruc: str) -> Credentials | None:
    document = _read_document(Path(path))
    entry = document.records.get(ruc)
    return entry[1] if entry else None


def update_credentials(path: str | Path, credentials: Credentials) -> bool:
    """Actualizar únicamente el RUC autenticado; conservar las demás líneas.

    Devuelve False si ya coincide. No crea un archivo nuevo ni sobrescribe
    un formato inválido. Escribe mediante reemplazo atómico en el directorio
    elegido por el usuario, sin generar copias de seguridad con secretos.
    """
    path = Path(path)
    document = _read_document(path)
    entry = document.records.get(credentials.ruc)
    if entry and entry[1] == credentials:
        return False
    if entry:
        i = entry[0]
        old = document.lines[i]
        ending = "\r\n" if old.endswith("\r\n") else "\n" if old.endswith("\n") else "\r" if old.endswith("\r") else ""
        document.lines[i] = credentials.as_line() + ending
    else:
        if document.lines and not document.lines[-1].endswith(("\n", "\r")):
            document.lines[-1] += document.newline
        document.lines.append(credentials.as_line() + document.newline)
    raw = "".join(document.lines).encode(document.encoding)
    if len(raw) > _MAX_BYTES:
        raise CredentialFileError("La actualización supera el límite de 1 MB.")
    temp = None
    try:
        fd, name = tempfile.mkstemp(prefix=".syscontable-cred-", dir=path.parent)
        temp = Path(name)
        with os.fdopen(fd, "wb") as output:
            output.write(raw)
            output.flush()
            os.fsync(output.fileno())
        if _read_bytes(path) != document.raw:
            raise CredentialFileError("El archivo cambió durante la actualización. Vuelve a intentarlo.")
        os.replace(temp, path)
    except OSError:
        raise CredentialFileError("No se pudo actualizar el archivo. Revisa sus permisos o si está abierto.") from None
    finally:
        if temp is not None:
            try:
                temp.unlink(missing_ok=True)
            except OSError:
                pass
    return True
