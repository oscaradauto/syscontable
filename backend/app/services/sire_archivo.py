"""Preparación conservadora de archivos de propuesta SIRE, sin conexión externa.

Anexos 2/3 RVIE (RS 112-2021 y 138-2023) y 8/11 RCE (RS 040-2022).
Solo operaciones individuales domiciliadas, en PEN, con perfil explícito.
La validación local no sustituye el validador oficial ni la revisión contable.
"""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from io import BytesIO
import re
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from backend.app.schemas.comprobante import DatosSire
from backend.app.services.sire_conciliacion_service import MAX_ARCHIVO, validar_periodo

ANEXOS = {("rvie", "COMPLEMENTAR"): 2, ("rvie", "REEMPLAZAR"): 3,
          ("rce", "COMPLEMENTAR"): 8, ("rce", "REEMPLAZAR"): 11}
# Los campos libres se omiten en reemplazo; para complemento se mantiene
# la estructura indicada expresamente en las notas 7 y 8 de los anexos.
CAMPOS = {("rvie", "COMPLEMENTAR"): 50, ("rvie", "REEMPLAZAR"): 33,
          ("rce", "COMPLEMENTAR"): 76, ("rce", "REEMPLAZAR"): 37}


@dataclass(frozen=True)
class ArchivoSire:
    nombre: str
    contenido: bytes
    cantidad: int
    omitidos_sunat: int
    anexo: int
    campos: int

    def resumen(self):
        return {"nombre": self.nombre, "sha256": sha256(self.contenido).hexdigest(),
                "cantidad": self.cantidad, "omitidos_sunat": self.omitidos_sunat,
                "anexo": self.anexo, "campos": self.campos}


class ArchivoInvalido(ValueError):
    def __init__(self, errores):
        self.errores = errores
        super().__init__("No se generó el archivo: hay requisitos pendientes.")


def ruc_valido(ruc):
    if not isinstance(ruc, str) or not re.fullmatch(r"[0-9]{11}", ruc):
        return False
    if ruc[:2] not in ("10", "15", "16", "17", "20"):
        return False
    suma = sum(int(a) * b for a, b in zip(ruc[:10], (5, 4, 3, 2, 7, 6, 5, 4, 3, 2)))
    return (11 - suma % 11) % 10 == int(ruc[-1])


def nombre_archivo(ruc, libro, periodo, accion, correlativo=1):
    validar_periodo(periodo)
    if not ruc_valido(ruc) or (libro, accion) not in ANEXOS:
        raise ValueError("RUC, libro o acción no válidos para el archivo SIRE.")
    if type(correlativo) is not int or not 1 <= correlativo <= 99:
        raise ValueError("El correlativo debe estar entre 01 y 99.")
    if accion == "COMPLEMENTAR":
        return f"{ruc}-{'CPF' if libro == 'rvie' else 'CP'}-{periodo}-{correlativo:02d}.txt"
    registro = "140400" if libro == "rvie" else "080400"
    return f"LE{ruc}{periodo}00{registro}021112.txt"


def _texto(value, etiqueta):
    if not isinstance(value, str) or not value.strip() or len(value) > 1500 or any(
        c == "|" or not c.isprintable() for c in value
    ):
        raise ValueError(f"{etiqueta}: texto obligatorio sin separadores ni caracteres de control.")
    return value.strip()


def _numero(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,8}", value) or int(value) == 0:
        raise ValueError("Número de comprobante: 1 a 8 dígitos, mayor a cero.")
    return value


def _serie(value, tipo, fisico):
    patron = r"[0-9]{4}" if fisico else (
        r"(?:E001|F[A-Z0-9]{3})" if tipo == "01" else r"(?:EB01|B[A-Z0-9]{3})"
        if tipo == "03" else r"(?:E001|EB01|[FB][A-Z0-9]{3})")
    if not isinstance(value, str) or not re.fullmatch(patron, value):
        raise ValueError("Serie incompatible con el tipo y forma de emisión.")
    return value


def _fecha(value):
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("Fecha de emisión o referencia inválida.") from exc


def _importe(d, campo):
    try:
        v = Decimal(d[campo])
        if not v.is_finite() or abs(v) >= Decimal("1000000000000") or v != v.quantize(Decimal(".01")):
            raise ValueError()
        return v
    except (KeyError, TypeError, InvalidOperation, ValueError) as exc:
        raise ValueError(f"Importe inválido: {campo}.") from exc


def _f(v):
    return f"{v:.2f}" if v else "0.00"


def _linea(d, ruc, razon, libro, periodo, accion):
    if d.get("periodo_tributario") != periodo:
        raise ValueError("Asigna explícitamente el período tributario seleccionado.")
    if d.get("estado") not in ("REGISTRADO", "VALIDADO", "CONCILIADO"):
        raise ValueError("Comprobante observado o estado no admitido.")
    try:
        perfil = DatosSire.model_validate(d.get("datos_sire"))
    except ValueError as exc:
        raise ValueError("Completa y confirma los datos SIRE del comprobante.") from exc
    if not perfil.confirmado:
        raise ValueError("Falta confirmación del perfil tributario.")
    tipo = d.get("tipo")
    if tipo not in (("01", "03", "07", "08") if libro == "rvie" else ("01", "07", "08")):
        raise ValueError("Tipo de comprobante fuera del alcance de carga actual.")
    fecha = _fecha(d.get("fecha_emision"))
    mes = fecha.strftime("%Y%m")
    if mes != periodo:
        # No deducir plazos de anotación, ajustes o créditos de períodos previos.
        raise ValueError("Emisión de otro mes: requiere revisión tributaria fuera de este flujo.")
    if d.get("moneda") != "PEN" or d.get("tipo_cambio") is not None:
        raise ValueError("Solo se admiten comprobantes en PEN sin conversión monetaria.")
    fisico = perfil.forma_emision == "FISICO"
    if accion == "COMPLEMENTAR" and not fisico:
        raise ValueError("Este flujo de complemento admite solo comprobantes físicos autorizados del mes.")
    serie = _serie(d.get("serie"), tipo, fisico)
    numero = _numero(d.get("numero"))
    td, doc = d.get("tipo_documento"), d.get("contraparte")
    if libro == "rce" or tipo == "01" or td == "6":
        if td != "6" or not ruc_valido(doc) or doc == ruc:
            raise ValueError("Se requiere RUC válido de una contraparte diferente al generador.")
    elif td != "1" or not isinstance(doc, str) or not re.fullmatch(r"[0-9]{8}", doc) or int(doc) == 0:
        raise ValueError("Se requiere DNI válido o RUC para el cliente identificado.")
    nombre = _texto(d.get("razon_social"), "Razón social de la contraparte")
    montos = {k: _importe(d, k) for k in (
        "base", "igv", "base_exonerada", "base_inafecta", "isc", "otros_tributos", "otros_cargos", "total")}
    if any(montos[k] != 0 for k in ("isc", "otros_tributos", "otros_cargos")):
        raise ValueError("ISC, otros tributos y cargos requieren tratamiento especial.")
    b, i, e, n, t = (montos[k] for k in ("base", "igv", "base_exonerada", "base_inafecta", "total"))
    signo = -1 if tipo == "07" else 1
    if any(v * signo < 0 for v in (b, i, e, n, t)) or t == 0 or b + i + e + n != t:
        raise ValueError("Signo o suma de importes inconsistente; no se admiten anulaciones ni totales cero.")
    if (b == 0) != (i == 0):
        raise ValueError("Base gravada e IGV inconsistentes.")
    ref = ["", "", "", ""]
    if tipo in ("07", "08"):
        fref = _fecha(d.get("fecha_emision_modificada"))
        tref = d.get("tipo_comprobante_modificado")
        if tref not in (("01", "03") if libro == "rvie" else ("01",)) or fref > fecha:
            raise ValueError("Referencia original no admitida o posterior a la nota.")
        if fref.strftime("%Y%m") != periodo:
            raise ValueError("Nota referida a otro período: requiere reglas especiales.")
        sref = d.get("serie_modificada")
        _serie(sref, tref, bool(re.fullmatch(r"[0-9]{4}", sref or "")))
        if tref == "01" and td != "6":
            raise ValueError("Nota de factura requiere RUC del cliente.")
        ref = [fref.strftime("%d/%m/%Y"), tref, sref, _numero(d.get("numero_modificado"))]
    elif any(d.get(key) for key in ("fecha_emision_modificada", "tipo_comprobante_modificado", "serie_modificada", "numero_modificado")):
        raise ValueError("Una factura o boleta no admite referencia de nota.")
    campos = [""] * CAMPOS[libro, accion]
    def poner(mapping):
        for pos, value in mapping.items():
            campos[pos - 1] = value
    poner({1:ruc, 2:razon, 3:periodo, 5:fecha.strftime("%d/%m/%Y"), 7:tipo, 8:serie})
    # Fecha de vencimiento/pago del anexo no es la fecha de crédito comercial.
    # No trasladar automáticamente la fecha de vencimiento de factura.
    cero = "0.00"
    if libro == "rvie":
        if perfil.destino_rce is not None or perfil.clasificacion_rce is not None:
            raise ValueError("Perfil de compras aplicado a una venta.")
        poner({9:numero, 11:td, 12:doc, 13:nombre, 14:cero, 15:_f(b), 16:cero, 17:_f(i),
               18:cero, 19:_f(e), 20:_f(n), 21:cero, 22:cero, 23:cero, 24:cero,
               25:cero, 26:_f(t), 27:"PEN", 29:ref[0], 30:ref[1], 31:ref[2], 32:ref[3]})
    else:
        if perfil.destino_rce is None or perfil.clasificacion_rce is None:
            raise ValueError("Indica destino del crédito fiscal y clasificación de bienes/servicios.")
        dest = {"DG":15, "DGNG":17, "DNG":19}[perfil.destino_rce]
        poner({10:numero, 12:td, 13:doc, 14:nombre,
               **{pos:cero for pos in range(15, 25)},
               21:_f(e+n), 25:_f(t), 26:"PEN", 28:ref[0], 29:ref[1], 30:ref[2], 32:ref[3],
               33:"" if perfil.clasificacion_rce == "NO_APLICA" else perfil.clasificacion_rce,
               36:cero})
        poner({dest:_f(b), dest+1:_f(i)})
    return "|".join(campos) + "|\r\n"


def generar_archivo(comparacion, ruc, razon, libro, periodo, accion, correlativo=1):
    """No omite candidatos problemáticos. Devuelve ZIP determinista o errores."""
    nombre = nombre_archivo(ruc, libro, periodo, accion, correlativo)
    razon = _texto(razon, "Razón social de la empresa")
    errores, lineas = [], []
    omitidos = 0
    for idx, fila in enumerate(comparacion["filas"], 1):
        estado = fila["estado"]
        locales = fila.get("local", [])
        fuente = fila.get("sunat", [])
        if estado == "REVISAR" or (accion == "COMPLEMENTAR" and estado == "DIFERENTE"):
            errores.append(f"Fila {idx}: resuelve la revisión manual antes de generar el archivo.")
            continue
        if accion == "REEMPLAZAR" and not locales:
            omitidos += len(fuente)
        if not locales or (accion == "COMPLEMENTAR" and estado != "SOLO_LOCAL"):
            continue
        if len(locales) != 1:
            errores.append(f"Fila {idx}: identidad local ambigua.")
            continue
        d = locales[0]
        try:
            lineas.append(_linea(d, ruc, razon, libro, periodo, accion))
        except ValueError as exc:
            errores.append(f"Comprobante #{d.get('id', idx)}: {exc}")
    if not lineas and not errores:
        errores.append("No hay comprobantes locales candidatos para esta acción.")
    if errores:
        raise ArchivoInvalido(errores)
    contenido = "".join(lineas).encode("utf-8")
    if len(contenido) > MAX_ARCHIVO:
        raise ArchivoInvalido(["El TXT supera el límite local de 20 MB."])
    stream = BytesIO()
    with ZipFile(stream, "w") as z:
        info = ZipInfo(nombre, date_time=(1980, 1, 1, 0, 0, 0))
        info.compress_type = ZIP_DEFLATED
        z.writestr(info, contenido)
    zip_bytes = stream.getvalue()
    if len(zip_bytes) > MAX_ARCHIVO:
        raise ArchivoInvalido(["El ZIP supera el límite local de 20 MB."])
    return ArchivoSire(nombre[:-4]+".zip", zip_bytes, len(lineas), omitidos,
                       ANEXOS[libro, accion], CAMPOS[libro, accion])
