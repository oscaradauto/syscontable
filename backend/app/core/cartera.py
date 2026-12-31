"""Cálculo exacto de saldos y asientos de liquidación sin modificar el origen."""
from decimal import Decimal
from backend.app.core.diario import importe, CERO


def contrapartida(origen):
    venta = origen.tipo_operacion == "VENTA"
    if origen.tipo_operacion not in ("VENTA", "COMPRA") or origen.documento.get("moneda") != "PEN":
        raise ValueError("Asiento de origen fuera del alcance de cartera.")
    total = importe(origen.total)
    lineas = list(origen.lineas)
    if total <= CERO or sum(importe(l.debe) for l in lineas) != total or sum(importe(l.haber) for l in lineas) != total:
        raise ValueError("El asiento original no está cuadrado.")
    comerciales = [l for l in lineas if l.cuenta_codigo.startswith(("12", "13") if venta else ("42", "43"))]
    if len(comerciales) != 1 or (importe(comerciales[0].debe), importe(comerciales[0].haber)) != (
            (total, CERO) if venta else (CERO, total)):
        raise ValueError("Contrapartida comercial de origen no reconocida.")
    return comerciales[0]


def estado_cartera(total, movimientos):
    """Movimientos en orden de fecha e ID; jamás saldo negativo o superior al original."""
    total = importe(total)
    neto = CERO
    anteriores = {}
    revertidos = set()
    for m in sorted(movimientos, key=lambda x: (x.fecha, x.id)):
        valor = importe(m.importe)
        if valor <= CERO:
            raise ValueError("Importe de liquidación no válido.")
        if m.reversion_de_id is None:
            neto += valor
            anteriores[m.id] = m
        else:
            origen = anteriores.get(m.reversion_de_id)
            if (origen is None or m.reversion_de_id in revertidos or
                any(getattr(origen,k) != getattr(m,k) for k in ("asiento_origen_id","importe","cuenta_efectivo","nombre_efectivo","cuenta_comercial","nombre_comercial"))):
                raise ValueError("Reverso de cartera inconsistente.")
            revertidos.add(origen.id)
            neto -= valor
        if not CERO <= neto <= total:
            raise ValueError("Historial de cartera inconsistente con el saldo original.")
    return neto, total-neto, revertidos


def lineas_liquidacion(operacion, monto, efectivo, comercial, reverso=False):
    monto = importe(monto)
    if monto <= CERO or operacion not in ("VENTA","COMPRA") or not efectivo[0].startswith("10") or not comercial[0].startswith(
            ("12","13") if operacion == "VENTA" else ("42","43")):
        raise ValueError("Cuentas o importe de liquidación no válidos.")
    efectivo_debe = (operacion == "VENTA") != reverso
    def linea(orden, cuenta, concepto, debe):
        return dict(orden=orden, cuenta_codigo=cuenta[0], cuenta_nombre=cuenta[1], concepto=concepto,
                    debe=str(monto if debe else CERO), haber=str(CERO if debe else monto))
    e = linea(1 if efectivo_debe else 2, efectivo, "Movimiento de efectivo", efectivo_debe)
    c = linea(2 if efectivo_debe else 1, comercial, "Liquidación comercial", not efectivo_debe)
    return sorted([e,c], key=lambda l:l["orden"])


def registro_diario(m):
    origen = m.origen
    c = contrapartida(origen)
    if m.cuenta_comercial != c.cuenta_codigo or m.fecha < origen.fecha_contable:
        raise ValueError("Movimiento de cartera no coincide con el asiento original.")
    reverso = m.reversion_de_id is not None
    tipo = "COBRO" if origen.tipo_operacion == "VENTA" else "PAGO"
    tipo = "REVERSO_" + tipo if reverso else tipo
    d = origen.documento
    glosa = f"{tipo.replace('_',' ')} {d['tipo']} {d['serie']}-{d['numero']} · {m.referencia}"
    return dict(id=f"CP-{m.id}", comprobante_id=origen.comprobante_id, periodo=m.fecha.strftime("%Y%m"),
                fecha_contable=m.fecha.isoformat(), tipo_operacion=tipo, glosa=glosa,
                documento=d, total=str(m.importe), fecha_creacion=m.fecha_creacion.isoformat(),
                lineas=lineas_liquidacion(origen.tipo_operacion,m.importe,
                     (m.cuenta_efectivo,m.nombre_efectivo),(m.cuenta_comercial,m.nombre_comercial),reverso),
                asiento_origen_id=origen.id)
