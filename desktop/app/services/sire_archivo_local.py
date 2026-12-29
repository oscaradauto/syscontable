"""Inspección del ZIP preparado: sin red, sin extracción a rutas del archivo."""
from base64 import b64decode
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import re
import tempfile
from zipfile import BadZipFile, ZipFile
from zlib import error as ZlibError

MAX_ARCHIVO = 20 * 1024 * 1024
ESTRUCTURAS = {2: 50, 3: 33, 8: 76, 11: 37}
MANIFIESTO = ("nombre", "sha256", "cantidad", "omitidos_sunat", "anexo", "campos")


@dataclass(frozen=True)
class VistaArchivo:
    nombre_zip: str
    zip_bytes: bytes
    nombre_txt: str
    txt_bytes: bytes
    lineas: tuple[str, ...]
    campos: int


def inspeccionar_archivo(respuesta, manifiesto):
    """Verifica los bytes exactos de la revisión; la vista previa no certifica SUNAT."""
    if (not isinstance(respuesta, dict) or not isinstance(manifiesto, dict)
            or any(key not in manifiesto or key not in respuesta or respuesta[key] != manifiesto[key]
                   for key in MANIFIESTO)):
        raise ValueError("El archivo no coincide con el manifiesto de revisión.")
    nombre, campos, cantidad = (manifiesto[k] for k in ("nombre", "campos", "cantidad"))
    if (not isinstance(nombre, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}\.zip", nombre)
            or type(cantidad) is not int or not 1 <= cantidad <= 100000
            or type(manifiesto["anexo"]) is not int or type(campos) is not int
            or ESTRUCTURAS.get(manifiesto["anexo"]) != campos
            or not isinstance(manifiesto["sha256"], str)
            or not re.fullmatch(r"[0-9a-f]{64}", manifiesto["sha256"])
            or type(manifiesto["omitidos_sunat"]) is not int or manifiesto["omitidos_sunat"] < 0):
        raise ValueError("Manifiesto del archivo SIRE no reconocido.")
    b64 = respuesta.get("archivo_b64")
    if not isinstance(b64, str) or len(b64) > 4 * ((MAX_ARCHIVO + 2) // 3):
        raise ValueError("ZIP vacío o superior a 20 MB.")
    zip_bytes = b64decode(b64, validate=True)
    if (not zip_bytes or len(zip_bytes) > MAX_ARCHIVO
            or sha256(zip_bytes).hexdigest() != manifiesto["sha256"]):
        raise ValueError("La huella SHA-256 del ZIP difiere de la revisión.")
    nombre_txt = nombre[:-4] + ".txt"
    try:
        with ZipFile(BytesIO(zip_bytes)) as z:
            entries = z.infolist()
            if (len(entries) != 1 or entries[0].filename != nombre_txt
                    or entries[0].is_dir() or not 0 < entries[0].file_size <= MAX_ARCHIVO):
                raise ValueError("El ZIP debe contener un único TXT con el nombre esperado.")
            with z.open(entries[0]) as f:
                txt = f.read(MAX_ARCHIVO + 1)
    except (BadZipFile, RuntimeError, NotImplementedError, OSError, ZlibError) as exc:
        raise ValueError("No se pudo leer el ZIP preparado.") from exc
    if len(txt) > MAX_ARCHIVO or not txt.endswith(b"|\r\n"):
        raise ValueError("El TXT no respeta el tamaño o terminador esperado.")
    lineas = tuple(txt.decode("utf-8").split("\r\n")[:-1])
    if len(lineas) != cantidad or any(
            not ln.endswith("|") or ln.count("|") != campos
            or any(not c.isprintable() for c in ln) for ln in lineas):
        raise ValueError("Cantidad de registros, campos o separadores distinta al manifiesto.")
    total_pos = 25 if manifiesto["anexo"] in (2, 3) else 24
    for ln in lineas:
        valores = ln.split("|")
        if not re.fullmatch(r"-?[0-9]{1,12}\.[0-9]{2}", valores[total_pos]) or valores[total_pos + 1] != "PEN":
            raise ValueError("Importe total o moneda fuera del alcance del archivo SIRE.")
    return VistaArchivo(nombre, zip_bytes, nombre_txt, txt, lineas, campos)


def guardar_archivo_exacto(path, nombre, contenido):
    """Mantiene nombre y bytes de la revisión, sin dejar un archivo parcial."""
    destino = Path(path)
    if destino.name != nombre:
        raise ValueError("Conserva exactamente el nombre del archivo.")
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=destino.parent, prefix=".sire-", delete=False) as f:
            tmp = Path(f.name)
            f.write(contenido)
        tmp.replace(destino)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)
