"""Lector acotado de TXT/ZIP original de SIRE, sin extraer rutas."""
from dataclasses import dataclass
from io import BytesIO
from zipfile import BadZipFile, ZipFile, is_zipfile
import re

MAX_BYTES = 20 * 1024 * 1024
MAX_PAQUETE = MAX_BYTES + 128 * 1024  # envoltura local de varias partes
MAX_FILAS = 20_000
MAX_ARCHIVOS = 100
MAX_COLUMNAS = 150
@dataclass(frozen=True)
class TxtOriginal:
    nombre: str
    contenido: bytes
    filas: tuple[tuple[str, ...], ...]


def _nombre_seguro(nombre):
    # Descartar rutas, caracteres especiales y nombres reservados del ZIP.
    base = str(nombre).replace("\\", "/").rsplit("/", 1)[-1]
    base = re.sub(r"[^A-Za-z0-9_.-]", "_", base)[:110].strip(". ")
    if not base.lower().endswith(".txt"):
        base = "registro.txt"
    return base


def _textos(paquete, nombre):
    """Lee TXT/ZIP y el ZIP agrupador de múltiples partes, sin extraer rutas."""
    if paquete is None:
        return ()
    if not isinstance(paquete, bytes) or not paquete or len(paquete) > MAX_PAQUETE:
        raise ValueError("El archivo original está vacío o supera el límite de descarga.")
    salida, total, filas_total = [], 0, 0

    def leer(data, label, profundidad=0):
        nonlocal total, filas_total
        if is_zipfile(BytesIO(data)):
            if profundidad >= 2:
                raise ValueError("El ZIP tiene demasiados niveles de archivos.")
            with ZipFile(BytesIO(data)) as z:
                entries = [e for e in z.infolist() if not e.is_dir()]
                if not entries or len(entries) > MAX_ARCHIVOS or sum(e.file_size for e in entries) > MAX_PAQUETE:
                    raise ValueError("El ZIP supera los límites de archivos o tamaño.")
                for e in entries:
                    ext = e.filename.lower().rsplit(".", 1)[-1]
                    if ext not in ("txt", "zip"):
                        # Constancias/reportes de otro formato se conservan en el ZIP original.
                        continue
                    if ext == "zip" and profundidad != 0:
                        raise ValueError("ZIP anidado no reconocido.")
                    with z.open(e) as f:
                        contenido = f.read(MAX_PAQUETE + 1)
                    if len(contenido) > MAX_PAQUETE:
                        raise ValueError("Una parte supera el límite de descarga.")
                    if ext == "zip" and not is_zipfile(BytesIO(contenido)):
                        raise ValueError("Una parte ZIP está dañada.")
                    if ext == "txt" and is_zipfile(BytesIO(contenido)):
                        raise ValueError("Una parte TXT no es texto.")
                    leer(contenido, e.filename, profundidad + 1)
            return
        if data.startswith(b"PK") or b"\x00" in data:
            raise ValueError("Se esperaba un archivo TXT de SUNAT.")
        total += len(data)
        if total > MAX_BYTES or len(salida) >= MAX_ARCHIVOS:
            raise ValueError("Los TXT descomprimidos superan los límites de descarga.")
        try:
            contenido = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            contenido = data.decode("cp1252", errors="strict")
        filas = []
        for linea in contenido.splitlines():
            if not linea.strip():
                continue
            partes = linea.split("|")
            if len(partes) > MAX_COLUMNAS or any(len(c) > 32767 for c in partes):
                raise ValueError("El TXT tiene demasiadas columnas o un campo demasiado largo para Excel.")
            filas.append(tuple(partes))
            filas_total += 1
            if filas_total > MAX_FILAS + MAX_ARCHIVOS:
                raise ValueError("El archivo supera el límite de filas de la vista de consulta.")
        salida.append(TxtOriginal(f"{len(salida)+1:03d}_{_nombre_seguro(label)}", data, tuple(filas)))

    try:
        leer(paquete, nombre)
    except (BadZipFile, RuntimeError, NotImplementedError, OSError, UnicodeError) as exc:
        raise ValueError("No se pudo leer el archivo original de SUNAT.") from exc
    if not salida:
        raise ValueError("No se encontraron archivos TXT en la descarga. Conserva el ZIP original.")
    return tuple(salida)


