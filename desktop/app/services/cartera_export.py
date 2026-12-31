"""Excel de cartera, solo los datos consultados y filtrados."""
from decimal import Decimal
from pathlib import Path
from tempfile import NamedTemporaryFile
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

COLUMNAS = (
    ("comprobante","Comprobante",155), ("contraparte","RUC/doc.",125),
    ("razon_social","Cliente / proveedor",255), ("fecha_emision","Emisión",110),
    ("fecha_contable","Fecha contable",115), ("vencimiento","Vencimiento",125),
    ("cuenta","Cuenta",100), ("total","Reconocido",130), ("liquidado","Liquidado",130),
    ("saldo","Pendiente",130), ("estado","Estado",125), ("dias_vencido","Días vencidos",120),
)
MONTOS = ("total","liquidado","saldo")


def valor(f, k):
    if k == "comprobante":
        return f"{f['tipo']} / {f['serie']}-{f['numero']}"
    if k in MONTOS:
        return Decimal(f[k])
    if k == "estado" and f["vencido"]:
        return f["estado"] + " · VENCIDO"
    return f[k] if f[k] is not None else "No informado"


def guardar_cartera(path, resultado, filas):
    wb = Workbook(write_only=True)
    temp = None
    def append(ws, values, header=False):
        cells=[]
        for v in values:
            c=WriteOnlyCell(ws,value=v)
            if isinstance(v,str):
                c.data_type="s"
            elif isinstance(v,Decimal):
                c.number_format="#,##0.00"
            if header:
                c.font=Font(bold=True,color="FFFFFF")
                c.fill=PatternFill("solid",fgColor="254B66")
            cells.append(c)
        ws.append(cells)
    try:
        summary=wb.create_sheet("Resumen")
        summary.column_dimensions["A"].width=35
        summary.column_dimensions["B"].width=100
        append(summary,["Concepto","Valor"],True)
        for k,v in (("RUC",resultado["ruc"]),("Operación",resultado["operacion"]),("Al",resultado["al"]),
                    ("Filas filtradas",len(filas)),("Moneda","PEN"),
                    *((k,sum((Decimal(f[k]) for f in filas),Decimal(0))) for k in MONTOS),
                    ("Alcance","Solo comprobantes contabilizados y movimientos locales registrados; no constituye conciliación bancaria.")):
            append(summary,[k,v])
        ws=wb.create_sheet("Cartera")
        ws.freeze_panes="C2"
        for i,(_,_,ancho) in enumerate(COLUMNAS,1):
            ws.column_dimensions[get_column_letter(i)].width=max(13,ancho/7)
        ws.auto_filter.ref=f"A1:{get_column_letter(len(COLUMNAS))}{len(filas)+1}"
        append(ws,[label for _,label,_ in COLUMNAS],True)
        for f in filas:
            append(ws,[valor(f,k) for k,_,_ in COLUMNAS])
        destino=Path(path)
        with NamedTemporaryFile(dir=destino.parent,suffix=".xlsx",delete=False) as out:
            temp=Path(out.name)
        wb.save(temp)
        temp.replace(destino)
    finally:
        wb.close()
        if temp:
            temp.unlink(missing_ok=True)
