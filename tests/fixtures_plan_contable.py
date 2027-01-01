"""Catálogo de ejemplo exclusivo para pruebas automatizadas."""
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
def cuentas_iniciales():
    return [dict(codigo=c, nombre=n, imputable=i, activa=True) for c, n, i in (*INICIAL, *DIARIO)]


