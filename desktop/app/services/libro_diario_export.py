"""Excel contable local, no formato de presentación SUNAT."""
from decimal import Decimal
from pathlib import Path
from tempfile import NamedTemporaryFile

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter


COLUMNAS = ("Asiento local", "Fecha contable", "Operación", "Tipo CP", "Serie", "Número",
            "RUC/doc. contraparte", "Razón social", "Glosa", "Cuenta", "Nombre de cuenta",
            "Concepto", "Debe PEN", "Haber PEN", "Origen", "Fecha emisión", "RUC empresa origen")


def filas_diario(resultado):
    for a in resultado["asientos"]:
        d = a["documento"]
        for l in a["lineas"]:
            yield (str(a["id"]), a["fecha_contable"], a["tipo_operacion"], d["tipo"], d["serie"], d["numero"],
                   d["contraparte"], d["razon_social"], a["glosa"], l["cuenta_codigo"], l["cuenta_nombre"],
                   l["concepto"], Decimal(l["debe"]), Decimal(l["haber"]), d["origen"], d["fecha_emision"],
                   d.get("empresa_ruc", resultado["ruc"]))


def guardar_diario_excel(path, resultado):
    wb = Workbook(write_only=True)
    tmp = None

    def append(ws, valores, header=False):
        cells = []
        for v in valores:
            c = WriteOnlyCell(ws, value=v)
            if isinstance(v, str):
                c.data_type = "s"  # no interpretar glosas ni nombres como fórmulas
            elif isinstance(v, Decimal):
                c.number_format = '#,##0.00;[Red]-#,##0.00'
            if header:
                c.font = Font(bold=True, color="FFFFFF")
                c.fill = PatternFill("solid", fgColor="254B66")
            cells.append(c)
        ws.append(cells)

    try:
        summary = wb.create_sheet("Resumen")
        summary.column_dimensions["A"].width = 32
        summary.column_dimensions["B"].width = 65
        append(summary, ("Concepto", "Información"), True)
        for k, v in (
            ("RUC", resultado["ruc"]), ("Período", resultado["periodo"]),
            ("Asientos registrados", len(resultado["asientos"])),
            ("Debe PEN", Decimal(resultado["total_debe"])), ("Haber PEN", Decimal(resultado["total_haber"])),
            ("Alcance", "Diario local: reconocimiento, cobros, pagos y reversos; no formato oficial de presentación."),
        ):
            append(summary, (k, v))
        ws = wb.create_sheet("Libro Diario")
        ws.freeze_panes = "A2"
        for i, width in enumerate((15, 16, 14, 12, 13, 18, 22, 40, 35, 15, 42, 32, 18, 18, 14, 16, 20), 1):
            ws.column_dimensions[get_column_letter(i)].width = width
        n = sum(len(a["lineas"]) for a in resultado["asientos"])
        ws.auto_filter.ref = f"A1:{get_column_letter(len(COLUMNAS))}{n+1}"
        append(ws, COLUMNAS, True)
        for row in filas_diario(resultado):
            append(ws, row)
        destino = Path(path)
        with NamedTemporaryFile(dir=destino.parent, suffix=".xlsx", delete=False) as f:
            tmp = Path(f.name)
        wb.save(tmp)
        tmp.replace(destino)
    finally:
        wb.close()
        if tmp is not None:
            tmp.unlink(missing_ok=True)
