"""Datos compartidos por tablas e informe Excel, sin formato de presentación SUNAT."""
from decimal import Decimal
from pathlib import Path
from tempfile import NamedTemporaryFile

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter


# clave, etiqueta en pantalla/Excel, ancho de columna (px)
BALANCE = (
    ("cuenta", "Cuenta", 100), ("nombre", "Nombre", 230),
    ("anterior_deudor", "Anterior deudor", 135), ("anterior_acreedor", "Anterior acreedor", 145),
    ("debe", "Debe", 130), ("haber", "Haber", 130),
    ("final_deudor", "Final deudor", 135), ("final_acreedor", "Final acreedor", 140),
)
MAYOR = (
    ("cuenta", "Cuenta", 100), ("nombre", "Nombre de cuenta", 210),
    ("fecha", "Fecha contable", 120), ("asiento_id", "Asiento", 85),
    ("documento", "Comprobante", 150), ("contraparte", "Doc. contraparte", 140),
    ("glosa", "Glosa", 190), ("debe", "Debe", 130), ("haber", "Haber", 130),
    ("saldo_deudor", "Saldo deudor", 135), ("saldo_acreedor", "Saldo acreedor", 135),
)
CARTERA = (
    ("fecha", "Fecha contable", 120), ("asiento_id", "Asiento", 85),
    ("documento", "Comprobante", 155), ("fecha_emision", "F. emisión", 115),
    ("contraparte", "Doc. contraparte", 140), ("razon_social", "Razón social", 260),
    ("cuenta", "Cuenta", 100), ("importe", "Importe reconocido", 175),
)
GRUPOS = (
    ("grupo", "Grupo contable", 310), ("cuentas", "Ctas. registradas", 145),
    ("anterior", "Anterior neto", 145), ("debe", "Debe", 130), ("haber", "Haber", 130),
    ("final", "Final neto", 145),
)
MONTOS = frozenset(("anterior_deudor", "anterior_acreedor", "debe", "haber", "final_deudor",
                    "final_acreedor", "saldo_deudor", "saldo_acreedor", "importe", "anterior", "final"))
VISTAS = (
    ("Balance de comprobación", BALANCE),
    ("Libro Mayor", MAYOR),
    ("Por cobrar reconocidas", CARTERA),
    ("Por pagar reconocidas", CARTERA),
    ("Movimientos por grupo", GRUPOS),
)


def filas_informe(resultado, vista, cuenta=None):
    if vista == 0:
        return resultado["balance"]
    if vista == 1:
        return [f for f in resultado["movimientos"] if cuenta is None or f["cuenta"] == cuenta]
    if vista in (2, 3):
        op = "VENTA" if vista == 2 else "COMPRA"
        return [f for f in resultado["cartera"] if f["operacion"] == op]
    if vista == 4:
        return resultado["grupos"]
    raise ValueError("Informe no reconocido.")


def valor_columna(fila, clave):
    if clave == "documento":
        return f"{fila['tipo']} / {fila['serie']}-{fila['numero']}"
    valor = fila[clave]
    if clave in MONTOS:
        return Decimal(valor)
    if clave in ("asiento_id", "cuenta", "contraparte"):
        return str(valor)
    return valor


def guardar_informes_excel(path, resultado):
    wb = Workbook(write_only=True)
    tmp = None

    def append(ws, valores, header=False):
        cells = []
        for v in valores:
            c = WriteOnlyCell(ws, value=v)
            if isinstance(v, str):
                c.data_type = "s"  # No interpretar nombres, códigos y glosas como fórmulas.
            elif isinstance(v, Decimal):
                c.number_format = "#,##0.00;[Red]-#,##0.00"
            if header:
                c.font = Font(bold=True, color="FFFFFF")
                c.fill = PatternFill("solid", fgColor="254B66")
            cells.append(c)
        ws.append(cells)

    try:
        ws = wb.create_sheet("Resumen")
        ws.column_dimensions["A"].width = 40
        ws.column_dimensions["B"].width = 100
        append(ws, ("Concepto", "Información"), True)
        for k, v in (
            ("RUC", resultado["ruc"]), ("Desde", resultado["desde"]), ("Hasta", resultado["hasta"]),
            ("Moneda", "PEN"), ("Asientos anteriores registrados", resultado["asientos_anteriores"]),
            ("Asientos del rango registrados", resultado["asientos_rango"]),
            ("Ventas locales sin asiento (rango)", resultado["pendientes_ventas"]),
            ("Compras locales sin asiento (rango)", resultado["pendientes_compras"]),
            ("Comprobantes sin período (empresa)", resultado["sin_periodo"]),
            ("Debe del rango", Decimal(resultado["totales"]["debe"])),
            ("Haber del rango", Decimal(resultado["totales"]["haber"])),
            ("Cuadratura de registros locales", "Sí" if resultado["cuadrado"] else "No"),
            ("Importe de ventas reconocido", Decimal(resultado["cartera_totales"]["VENTA"])),
            ("Importe de compras reconocido", Decimal(resultado["cartera_totales"]["COMPRA"])),
            ("Alcance", resultado["alcance"]),
            ("Signo neto", "Positivo = deudor; negativo = acreedor. No equivale a stock ni caja conciliada."),
        ):
            append(ws, (k, v))
        for i, (titulo, cols) in enumerate(VISTAS):
            ws = wb.create_sheet(titulo)
            ws.freeze_panes = "C2"
            for j, (_, _, ancho) in enumerate(cols, 1):
                ws.column_dimensions[get_column_letter(j)].width = max(12, ancho / 7)
            rows = filas_informe(resultado, i)
            ws.auto_filter.ref = f"A1:{get_column_letter(len(cols))}{len(rows)+1}"
            append(ws, [label for _, label, _ in cols], True)
            for f in rows:
                append(ws, [valor_columna(f, k) for k, _, _ in cols])
            if i == 0:
                append(ws, ["", "TOTAL", *[Decimal(resultado["totales"][k]) for k, _, _ in cols[2:]]])
        destino = Path(path)
        with NamedTemporaryFile(dir=destino.parent, suffix=".xlsx", delete=False) as f:
            tmp = Path(f.name)
        wb.save(tmp)
        tmp.replace(destino)
    finally:
        wb.close()
        if tmp is not None:
            tmp.unlink(missing_ok=True)
