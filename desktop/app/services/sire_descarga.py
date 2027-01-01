"""Exportación de consultas SIRE; nunca genera un archivo para enviar a SUNAT."""
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from tempfile import NamedTemporaryFile
import re

from desktop.app.services.sire_conceptos import analizar_xml_paquete, aplicar_conceptos
from backend.app.core.sire_texto import TxtOriginal, _textos, MAX_BYTES, MAX_PAQUETE, MAX_FILAS, MAX_ARCHIVOS, MAX_COLUMNAS
IMPORTE = re.compile(r"[+-]?\s*\d{1,12}(?:\.\d{1,2})?")

ENCABEZADOS = ("CAR SUNAT", "Fecha emisión", "Tipo CP", "Serie", "Número", "Número final",
               "Tipo doc. contraparte", "Documento contraparte", "Razón social contraparte",
               "Moneda documento", "Base gravada", "IGV", "Total archivo", "Cuenta contable", "Observaciones", "Concepto")
CAMPOS = ("car", "fecha_emision", "tipo", "serie", "numero", "numero_final", "tipo_documento",
          "contraparte", "razon_social", "moneda", "base", "igv", "total", "cuenta_contable", "observaciones", "concepto")


@dataclass
class ConsultaExportable:
    libro: str
    periodo: str
    ruc: str
    origen: str
    ticket: str
    paquete: bytes | None
    archivos: tuple[TxtOriginal, ...]
    documentos: list[dict] | None
    aviso: str = ""
    clasificaciones_consultadas: bool = False
    aviso_xml: str = ""


def _decimal(value):
    if value is None or str(value).strip() == "":
        return None
    value = str(value).strip()
    if not IMPORTE.fullmatch(value):
        raise ValueError("Importe no reconocido.")
    try:
        return Decimal(value.replace(" ", "")).quantize(Decimal("0.01"))
    except InvalidOperation as exc:
        raise ValueError("Importe no reconocido.") from exc


def _fecha(valor):
    if not valor:
        return ""
    for fmt in ("%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(valor, fmt).date().isoformat()
        except ValueError:
            continue
    raise ValueError("Fecha no reconocida.")


def _cabecera(fila):
    return len(fila) >= 26 and "ruc" in fila[0].lower() and "period" in fila[2].lower().replace("í", "i") and "car" in fila[3].lower()


def _sumar(xs):
    valores = [_decimal(x) for x in xs]
    return sum((v or Decimal("0") for v in valores), Decimal("0")) if any(v is not None for v in valores) else None


def _documento(fila, libro, periodo, ruc):
    """Solo interpreta el prefijo RUC/período/CAR conocido de anexos 2 y 8.

    No aplica el parser de propuestas al registro presentado ni asume otros formatos.
    Los campos/moneda de archivo se conservan; no se convierte moneda.
    """
    c = [x.strip() for x in fila]
    venta = libro == "rvie"
    if len(c) < (27 if venta else 26) or not re.fullmatch(r"[0-9]{11}", c[0]) or not re.fullmatch(r"[0-9]{6}", c[2]):
        raise ValueError("Estructura de registro no reconocida.")
    if not ruc or c[0] != ruc or c[2] != periodo:
        raise PermissionError("El RUC o período del TXT no coincide con la empresa y período de consulta.")
    if not re.fullmatch(r"[0-9]{2}", c[6]):
        raise ValueError("Tipo de documento no reconocido.")
    moneda = c[26 if venta else 25]
    if moneda and not re.fullmatch(r"[A-Z]{3}", moneda):
        raise ValueError("Moneda de documento no reconocida.")
    obs = []
    total = _decimal(c[25 if venta else 24])
    if venta:
        base, igv = _decimal(c[14]), _decimal(c[16])
        descuentos = any(_decimal(c[i]) not in (None, 0) for i in (15, 17))
        if descuentos:
            obs.append("Descuentos: revisar las columnas originales; base e IGV mostrados antes de descuentos.")
        componentes = _sumar(c[i] for i in range(13, 25) if i not in (15, 17)) if not descuentos else None
    else:
        base = _sumar(c[i] for i in (14, 16, 18))
        igv = _sumar(c[i] for i in (15, 17, 19))
        componentes = _sumar(c[14:24])
    # Comprobación aritmética informativa, no fiscal. No corregir los importes del archivo.
    if componentes is not None and total is not None and abs(componentes - total) > Decimal("0.01"):
        obs.append("Revisar diferencia entre componentes y total informado.")
    return dict(zip(CAMPOS, (c[3], _fecha(c[4]), c[6], c[7], c[8 if venta else 9],
                             c[9 if venta else 10], c[10 if venta else 11], c[11 if venta else 12],
                             c[12 if venta else 13], moneda, base, igv, total, "", obs, "")))


def _observar(docs, libro):
    def identidad(d):
        numero = str(d.get("numero") or "").strip().upper()
        if numero.isdigit():
            numero = numero.lstrip("0") or "0"
        return (d.get("tipo"), str(d.get("serie") or "").upper(), numero,
                (d.get("tipo_documento"), d.get("contraparte")) if libro == "rce" else "")
    conteos = Counter(identidad(d) for d in docs)
    for d in docs:
        obs = d["observaciones"]
        if conteos[identidad(d)] > 1:
            obs.append("Identidad repetida en la consulta; no se excluyó de los totales.")
        if not d.get("fecha_emision") or not d.get("tipo") or not d.get("numero") or any(d.get(k) is None for k in ("base", "igv", "total")):
            obs.append("Datos incompletos; revisar original.")
        if not d.get("moneda") or d.get("moneda") != "PEN":
            obs.append("Moneda no PEN o no informada; verificar importes y tipo de cambio.")
        final = str(d.get("numero_final") or "")
        if final and (final.lstrip("0") != str(d.get("numero") or "").lstrip("0")):
            obs.append("Rango de comprobantes; no representa necesariamente un único documento.")
        d["observaciones"] = list(dict.fromkeys(obs))


def preparar_consulta(libro, periodo, ruc, origen, ticket, paquete=None, nombre="registro.txt", comparacion=None):
    if libro not in ("rvie", "rce") or origen not in ("PROPUESTA NO PRESENTADA", "REGISTRO PRESENTADO"):
        raise ValueError("Consulta no reconocida.")
    archivos = _textos(paquete, nombre)
    docs, aviso = None, ""
    if archivos:
        try:
            filas = [fila for archivo in archivos for i, fila in enumerate(archivo.filas)
                     if i != 0 or not _cabecera(fila)]
            for fila in filas:
                if len(fila) >= 26 and re.fullmatch(r"[0-9]{11}", fila[0].strip()) and re.fullmatch(r"[0-9]{6}", fila[2].strip()):
                    if ruc and (fila[0].strip() != ruc or fila[2].strip() != periodo):
                        raise PermissionError("El RUC o período del TXT no coincide con la empresa y período de consulta.")
            if not filas:
                aviso = "No hay filas de comprobantes en los TXT; no se certifica ausencia de operaciones."
            else:
                docs = [_documento(fila, libro, periodo, ruc) for fila in filas]
        except PermissionError as exc:
            # No abrir/exportar como datos contables un archivo de otra entidad/período.
            raise ValueError(str(exc)) from exc
        except ValueError:
            aviso = ("El formato del TXT no coincide con el detalle de comprobantes reconocido. "
                     "Se muestran y exportan los campos originales sin interpretar importes ni calcular totales.")
    elif comparacion is not None and origen == "PROPUESTA NO PRESENTADA":
        docs = []
        for f in comparacion["filas"]:
            for d in f["sunat"]:
                fila = {k: d.get(k, "") for k in CAMPOS}
                for campo in ("base", "igv", "total"):
                    fila[campo] = _decimal(d.get(campo))
                fila["cuenta_contable"] = ""
                fila["concepto"] = ""
                fila["observaciones"] = list(d.get("observaciones") or [])
                docs.append(fila)
        aviso = ("Vista de la comparación: no está disponible el TXT original en esta consulta. "
                 "Los totales se basan en los campos comparados.")
        if not docs:
            aviso = "La comparación no contiene comprobantes SUNAT. No se generó un TXT original."
    else:
        raise ValueError("No hay datos de consulta para exportar.")
    if docs is not None:
        _observar(docs, libro)
    consulta = ConsultaExportable(libro, periodo, ruc, origen, ticket, paquete, archivos, docs, aviso)
    if docs and paquete:
        try:
            resultado = analizar_xml_paquete(consulta)
            aplicar_conceptos(consulta, resultado)
            if resultado.xml_leidos or resultado.invalidos:
                consulta.aviso_xml = resultado.resumen()
            else:
                consulta.aviso_xml = "No se encontraron XML de comprobantes en la descarga SIRE."
        except ValueError as exc:
            consulta.aviso_xml = "No se pudieron procesar los XML del ZIP: " + str(exc)
    return consulta


def resumen_totales(consulta):
    """No sumar monedas distintas, ni ocultar campos sin importe informado."""
    grupos = defaultdict(lambda: [0, Decimal("0"), Decimal("0"), Decimal("0"), 0, 0, 0])
    for d in consulta.documentos or []:
        grupo = grupos[d.get("moneda") or "NO INFORMADA"]
        grupo[0] += 1
        for i, k in enumerate(("base", "igv", "total"), 1):
            if d.get(k) is None:
                grupo[i+3] += 1
            else:
                grupo[i] += d[k]
    return sorted(grupos.items())


def guardar_txts(folder, archivos):
    folder = Path(folder)
    destinos = [folder / x.nombre for x in archivos]
    if not destinos or any(p.exists() for p in destinos):
        raise ValueError("Selecciona una carpeta sin archivos TXT con estos nombres. No se sobrescriben archivos.")
    escritos = []
    try:
        for destino, archivo in zip(destinos, archivos):
            with destino.open("xb") as f:
                escritos.append(destino)
                f.write(archivo.contenido)
    except OSError:
        for p in escritos:
            p.unlink(missing_ok=True)
        raise
    return destinos


def guardar_excel(path, consulta):
    """Una hoja normalizada (si el formato coincide), resumen y todos los TXT.

    Strings remotos se fuerzan a tipo texto, incluso si comienzan con '='.
    No se ejecutan fórmulas ni se convierten códigos a números.
    """
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter
    from openpyxl.utils.exceptions import IllegalCharacterError

    wb = Workbook(write_only=True)

    def append(ws, valores, header=False):
        cells = []
        for valor in valores:
            c = WriteOnlyCell(ws, value=valor)
            if isinstance(valor, str):
                c.data_type = "s"
            elif isinstance(valor, Decimal):
                c.number_format = '#,##0.00;[Red]-#,##0.00'
            if header:
                c.font = Font(bold=True, color="FFFFFF")
                c.fill = PatternFill("solid", fgColor="254B66")
            cells.append(c)
        ws.append(cells)

    def hoja(nombre, headers, widths, cantidad):
        ws = wb.create_sheet(nombre)
        ws.freeze_panes = "A2"
        for i, width in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(i)].width = width
        ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{max(1, cantidad+1)}"
        append(ws, headers, True)
        return ws

    tmp = None
    try:
        ws = wb.create_sheet("Resumen")
        ws.column_dimensions["A"].width = 28
        for i in range(2, 9):
            ws.column_dimensions[get_column_letter(i)].width = 23
        append(ws, ("Concepto", "Información"), True)
        for k, v in (("Empresa RUC", consulta.ruc), ("Libro", consulta.libro.upper()),
                     ("Período", consulta.periodo), ("Origen", consulta.origen), ("Ticket", consulta.ticket),
                     ("TXT originales", len(consulta.archivos)),
                     ("Comprobantes interpretados", len(consulta.documentos) if consulta.documentos is not None else "No disponible"),
                     ("Aviso", consulta.aviso), ("Cuenta contable", "Clasificación local recuperada de MySQL; editar el Excel no actualiza la base." if consulta.clasificaciones_consultadas else "No se consultaron las clasificaciones de MySQL; los campos vacíos no certifican ausencia de cuenta."),
                     ("Concepto", "Descripciones de ítems de XML UBL asociados localmente; los vacíos indican falta de XML o descripción. No se verifica firma digital ni se guarda en MySQL."),
                     ("Alcance", "Importes informativos del archivo, sin conversión ni certificación fiscal. Incluyen duplicados si existen.")):
            append(ws, (k, v))
        if consulta.documentos is not None:
            append(ws, ("Moneda documento", "Comprobantes", "Base informada", "IGV informado", "Total informado",
                        "Sin base", "Sin IGV", "Sin total"), True)
            for moneda, grupo in resumen_totales(consulta):
                append(ws, (moneda, grupo[0], *(grupo[i] if grupo[i+3] < grupo[0] else None for i in range(1, 4)), *grupo[4:]))
            ds = hoja("Comprobantes", ENCABEZADOS, (30, 16, 12, 14, 20, 17, 18, 22, 42, 18, 18, 18, 20, 20, 65, 44), len(consulta.documentos))
            for d in consulta.documentos:
                append(ds, (" | ".join(d[k]) if k == "observaciones" else d.get(k) for k in CAMPOS))
        for i, archivo in enumerate(consulta.archivos, 1):
            n = max((len(f) for f in archivo.filas), default=1)
            raw = hoja(f"TXT {i:03d}", ("Archivo", "Fila no vacía", *(f"Campo {j}" for j in range(1, n+1))),
                       (35, 12, *([18]*n)), len(archivo.filas))
            for j, fila in enumerate(archivo.filas, 1):
                append(raw, (archivo.nombre, j, *fila))
        destino = Path(path)
        with NamedTemporaryFile(dir=destino.parent, suffix=".xlsx", delete=False) as f:
            tmp = Path(f.name)
        wb.save(tmp)
        tmp.replace(destino)
    except IllegalCharacterError as exc:
        raise ValueError("El TXT contiene caracteres incompatibles con Excel. Conserva el TXT original.") from exc
    finally:
        wb.close()
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def preparar_consulta_local(result, libro, periodo):
    """Vista del registro MySQL con período explícito; no es un archivo SIRE."""
    if (not isinstance(result, dict) or result.get("libro") != libro or result.get("periodo") != periodo
            or not re.fullmatch(r"[0-9]{11}", str(result.get("ruc", "")))
            or not isinstance(result.get("documentos"), list)):
        raise ValueError("La API no devolvió los comprobantes del período solicitado.")
    docs = []
    for item in result["documentos"]:
        d = {k: item.get(k, "") for k in CAMPOS}
        for k in ("base", "igv", "total"):
            d[k] = _decimal(d[k])
        d["observaciones"] = list(d.get("observaciones") or [])
        d["concepto"] = ""
        docs.append(d)
    _observar(docs, libro)
    return ConsultaExportable(libro, periodo, result["ruc"], "COMPROBANTES LOCALES", "", None, (), docs,
                              "Solo comprobantes registrados en MySQL con el período tributario asignado.")
