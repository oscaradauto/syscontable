"""Catálogo inicial parcial y lector de planes CSV personalizados."""
import csv
from io import StringIO
import re

# Selección orientativa de códigos PCGE 2019; no es el catálogo completo.
# Fuente: https://www.mef.gob.pe/contenidos/conta_publ/pcge/PCGE_2019.pdf
INICIAL = (
    ("60", "Compras", False), ("601", "Compras de mercaderías", False),
    ("6011", "Mercaderías adquiridas", True),
    ("602", "Compras de materias primas", False), ("6021", "Materias primas", True),
    ("603", "Materiales y suministros", False), ("6031", "Materiales auxiliares", True),
    ("6032", "Suministros", True), ("6033", "Repuestos", True),
    ("63", "Servicios de terceros", False), ("631", "Transporte y viajes", False),
    ("6311", "Transporte", False), ("63111", "Transporte de carga", True),
    ("63112", "Transporte de pasajeros", True), ("632", "Asesoría y consultoría", False),
    ("6321", "Asesoría administrativa", True), ("6322", "Asesoría legal y tributaria", True),
    ("6323", "Servicios de auditoría y contabilidad", True),
    ("634", "Mantenimiento y reparaciones", False), ("6343", "Mantenimiento de propiedad, planta y equipo", True),
    ("635", "Alquileres", False), ("6352", "Alquiler de edificaciones", True),
    ("636", "Servicios básicos", False), ("6361", "Electricidad", True),
    ("6363", "Agua", True), ("6364", "Telefonía", True), ("6365", "Internet", True),
    ("70", "Ventas", False), ("701", "Ventas de mercaderías", False),
    ("7012", "Ventas locales de mercaderías", False),
    ("70121", "Mercaderías a terceros (local)", True), ("70122", "Mercaderías a relacionadas (local)", True),
    ("702", "Ventas de productos terminados", False), ("7022", "Ventas locales de productos", False),
    ("70221", "Productos terminados a terceros (local)", True),
    ("703", "Ingresos por servicios", False), ("7032", "Servicios locales", False),
    ("70321", "Servicios a terceros (local)", True), ("70322", "Servicios a relacionadas (local)", True),
)
# Cuentas comerciales e IGV para el reconocimiento ordinario del Diario.
DIARIO = (
    ("10", "Efectivo y equivalentes de efectivo", False),
    ("101", "Caja", True),
    ("104", "Cuentas corrientes en instituciones financieras", False),
    ("1041", "Cuentas corrientes operativas", True),
    ("12", "Cuentas comerciales por cobrar a terceros", False),
    ("121", "Comprobantes por cobrar", False),
    ("1212", "Comprobantes emitidos en cartera", True),
    ("42", "Cuentas comerciales por pagar a terceros", False),
    ("421", "Comprobantes por pagar", False),
    ("4212", "Comprobantes emitidos", True),
    ("40", "Tributos y aportes por pagar", False),
    ("401", "Gobierno nacional", False),
    ("4011", "Impuesto general a las ventas", False),
    ("40111", "IGV cuenta propia", True),
    ("40116", "IGV destinado a operaciones gravadas", True),
)
COLUMNAS = ("codigo", "nombre", "imputable", "activa")


def cuentas_iniciales():
    return [dict(codigo=c, nombre=n, imputable=i, activa=True) for c, n, i in (*INICIAL, *DIARIO)]


def cuentas_diario_faltantes(actuales):
    existentes = {c["codigo"] for c in actuales}
    return [dict(codigo=c, nombre=n, imputable=i, activa=True) for c,n,i in DIARIO if c not in existentes]


def leer_plan_csv(contenido):
    if not contenido or len(contenido) > 2 * 1024 * 1024:
        raise ValueError("El CSV debe pesar como máximo 2 MB.")
    try:
        texto = contenido.decode("utf-8-sig")
    except UnicodeError:
        texto = contenido.decode("cp1252")
    delimitador = ";" if texto.splitlines()[0].count(";") > texto.splitlines()[0].count(",") else ","
    reader = csv.DictReader(StringIO(texto), delimiter=delimitador)
    if tuple(reader.fieldnames or ()) != COLUMNAS:
        raise ValueError("Usa la plantilla CSV: codigo,nombre,imputable,activa.")
    cuentas = []
    vistos = set()
    for row in reader:
        if len(cuentas) >= 5000:
            raise ValueError("El CSV admite hasta 5.000 cuentas.")
        c, n = ((row.get(k) or "").strip() for k in ("codigo", "nombre"))
        if None in row or not re.fullmatch(r"[0-9]{2,12}", c) or not n or len(n) > 200 or c in vistos:
            raise ValueError(f"Revisa código, nombre o duplicados en la fila {reader.line_num}.")
        valores = [(row.get(k) or "").strip() for k in ("imputable", "activa")]
        if any(v not in ("0", "1") for v in valores):
            raise ValueError(f"Usa 1 o 0 para imputable y activa en la fila {reader.line_num}.")
        vistos.add(c)
        cuentas.append(dict(codigo=c, nombre=n, imputable=valores[0] == "1", activa=valores[1] == "1"))
    if not cuentas:
        raise ValueError("El CSV no contiene cuentas.")
    return cuentas
