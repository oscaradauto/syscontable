"""Informes de lectura derivados exclusivamente del Diario local registrado."""
from collections import defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation
import re

CERO = Decimal("0.00")
CLAVES = ("anterior_deudor", "anterior_acreedor", "debe", "haber",
          "final_deudor", "final_acreedor")
ALCANCE = ("Solo asientos registrados en Syscontable, en PEN. El saldo anterior parte del "
           "historial local disponible; no incluye saldos externos. Cuentas comerciales: "
           "importes reconocidos, no saldos pendientes; los saldos pendientes y vencimientos se consultan en Cartera. "
           "Incluye liquidaciones registradas localmente; sin kárdex ni cierre completo.")


def validar_rango(desde, hasta):
    def mes(p):
        if not isinstance(p, str) or not re.fullmatch(r"[1-9][0-9]{3}(0[1-9]|1[0-2])", p):
            raise ValueError("Ingresa períodos válidos en formato AAAAMM.")
        return int(p[:4]) * 12 + int(p[4:])
    diferencia = mes(hasta) - mes(desde)
    if diferencia < 0 or diferencia >= 12:
        raise ValueError("El rango debe ser cronológico y no superar 12 meses.")


def _monto(value):
    n = Decimal(str(value))
    if not n.is_finite() or n < CERO or n != n.quantize(CERO):
        raise ValueError("El Diario contiene importes no válidos.")
    return n.quantize(CERO)


def _lados(neto, prefijo):
    return {prefijo + "_deudor": neto if neto > CERO else CERO,
            prefijo + "_acreedor": -neto if neto < CERO else CERO}


def _strings(data):
    return {k: format(v, ".2f") if isinstance(v, Decimal) else v for k, v in data.items()}


GRUPOS = (
    ("10", "Efectivo y equivalentes (10)"),
    ("inventario", "Inventarios (20–26, 28–29)"),
    ("12/13", "Cuentas comerciales por cobrar (12/13)"),
    ("42/43", "Cuentas comerciales por pagar (42/43)"),
    ("4011", "IGV registrado (4011)"),
    ("60/63", "Compras y servicios (60/63)"),
    ("70", "Ventas (70)"),
    ("otros", "Otras cuentas"),
)


def _grupo(codigo):
    if codigo.startswith("4011"):
        return "4011"
    p = codigo[:2]
    if p in ("20", "21", "22", "23", "24", "25", "26", "28", "29"):
        return "inventario"
    if p in ("12", "13"):
        return "12/13"
    if p in ("42", "43"):
        return "42/43"
    if p in ("60", "63"):
        return "60/63"
    return p if p in ("10", "70") else "otros"


def orden_asiento(identificador):
    return (1, int(identificador[3:])) if isinstance(identificador, str) and identificador.startswith("CP-") else (0, int(identificador))


def calcular_informes(asientos, desde, hasta):
    """Saldo anterior neto de líneas locales previas + movimientos del rango.

    No se suma el total de las facturas como efectivo ni se infieren existencias,
    vencimientos o pagos. Si un asiento no cuadra, se bloquea el informe completo.
    """
    validar_rango(desde, hasta)
    acumulado = defaultdict(lambda: dict(nombre="", anterior=CERO, debe=CERO, haber=CERO))
    movimientos, cartera = [], []
    n_anteriores = n_rango = 0
    cartera_totales = {"VENTA": CERO, "COMPRA": CERO}
    for a in sorted(asientos, key=lambda x: (x["periodo"], x["fecha_contable"], orden_asiento(x["id"]))):
        if a["periodo"] > hasta:
            continue
        try:
            fecha = date.fromisoformat(a["fecha_contable"])
            doc = a["documento"]
            if not isinstance(doc, dict) or any(not isinstance(doc.get(k), str)
                for k in ("tipo", "serie", "numero", "contraparte", "razon_social", "fecha_emision")):
                raise ValueError("Documento de origen incompleto.")
            if fecha.strftime("%Y%m") != a["periodo"] or a["documento"].get("moneda") != "PEN":
                raise ValueError("Período o moneda no reconocidos.")
            op = a["tipo_operacion"]
            reconocimiento = op in ("COMPRA", "VENTA")
            liquidacion = op in ("COBRO", "PAGO", "REVERSO_COBRO", "REVERSO_PAGO")
            if not a["lineas"] or not (reconocimiento or liquidacion):
                raise ValueError("Asiento sin líneas o tipo no reconocido.")
            total = _monto(a["total"])
            lineas = []
            ordenes = set()
            for l in sorted(a["lineas"], key=lambda x: x["orden"]):
                d, h = _monto(l["debe"]), _monto(l["haber"])
                if (d > CERO) == (h > CERO) or l["orden"] in ordenes or not re.fullmatch(r"[0-9]{2,12}", l["cuenta_codigo"]):
                    raise ValueError("Línea contable no válida.")
                ordenes.add(l["orden"])
                lineas.append((l, d, h))
            if total <= CERO or sum(d for _, d, _ in lineas) != total or sum(h for _, _, h in lineas) != total:
                raise ValueError("Asiento no cuadrado.")
            venta = op in ("VENTA", "COBRO", "REVERSO_COBRO")
            comerciales = [(l, d, h) for l,d,h in lineas
                            if l["cuenta_codigo"].startswith(("12", "13") if venta else ("42", "43"))]
            comercial_debe = venta if reconocimiento else (not venta) != op.startswith("REVERSO")
            if (len(comerciales) != 1 or
                    (comerciales[0][1:]) != ((total, CERO) if comercial_debe else (CERO, total))):
                raise ValueError("Contrapartida comercial no reconocida.")
            if liquidacion:
                efectivo = [l for l in lineas if l[0]["cuenta_codigo"].startswith("10")]
                if (len(lineas) != 2 or len(efectivo) != 1 or
                    efectivo[0][1:] != ((CERO,total) if comercial_debe else (total,CERO))):
                    raise ValueError("Liquidación comercial no reconocida.")
        except (ValueError, InvalidOperation, TypeError, KeyError, AttributeError) as exc:
            raise ValueError(f"Revisa el asiento local #{a['id']}: no se puede generar el informe con datos inconsistentes.") from exc

        anterior = a["periodo"] < desde
        if anterior:
            n_anteriores += 1
        else:
            n_rango += 1
        doc = a["documento"]
        for l, d, h in lineas:
            codigo = l["cuenta_codigo"]
            c = acumulado[codigo]
            c["nombre"] = l["cuenta_nombre"]  # último nombre registrado hasta el cierre
            if anterior:
                c["anterior"] += d - h
                continue
            c["debe"] += d
            c["haber"] += h
            movimiento = dict(asiento_id=a["id"], fecha=a["fecha_contable"], periodo=a["periodo"],
                              cuenta=codigo, nombre=l["cuenta_nombre"], glosa=a["glosa"],
                              orden=l["orden"], tipo=doc["tipo"], serie=doc["serie"], numero=doc["numero"],
                              contraparte=doc["contraparte"], razon_social=doc["razon_social"],
                              debe=d, haber=h)
            movimiento.update(_lados(c["anterior"] + c["debe"] - c["haber"], "saldo"))
            movimientos.append(_strings(movimiento))
        if not anterior and reconocimiento:
            l, _, _ = comerciales[0]
            cartera.append(_strings(dict(
                asiento_id=a["id"], operacion=a["tipo_operacion"], fecha=a["fecha_contable"],
                fecha_emision=doc["fecha_emision"], periodo=a["periodo"],
                cuenta=l["cuenta_codigo"], tipo=doc["tipo"], serie=doc["serie"], numero=doc["numero"],
                tipo_documento=doc.get("tipo_documento", ""), contraparte=doc["contraparte"],
                razon_social=doc["razon_social"], importe=total,
            )))
            cartera_totales[a["tipo_operacion"]] += total

    balance = []
    totales = dict.fromkeys(CLAVES, CERO)
    grupos = {k: {"grupo": nombre, "anterior": CERO, "debe": CERO, "haber": CERO, "final": CERO,
                  "cuentas": 0} for k, nombre in GRUPOS}
    for codigo, c in sorted(acumulado.items()):
        final = c["anterior"] + c["debe"] - c["haber"]
        row = dict(cuenta=codigo, nombre=c["nombre"], debe=c["debe"], haber=c["haber"],
                   **_lados(c["anterior"], "anterior"), **_lados(final, "final"))
        for k in CLAVES:
            totales[k] += row[k]
        balance.append(_strings(row))
        g = grupos[_grupo(codigo)]
        for k in ("anterior", "debe", "haber"):
            g[k] += c[k]
        g["final"] += final
        g["cuentas"] += 1
    # Un grupo es una suma neta de cuentas: no representa stock físico ni
    # conciliación bancaria. Las cuentas no registradas se identifican como tales.
    return dict(
        balance=balance, totales=_strings(totales),
        movimientos=sorted(movimientos, key=lambda x: (x["cuenta"], x["fecha"], orden_asiento(x["asiento_id"]), x["orden"])),
        cartera=cartera, cartera_totales=_strings(cartera_totales),
        grupos=[_strings(g) for g in grupos.values()],
        asientos_anteriores=n_anteriores, asientos_rango=n_rango,
        cuadrado=(totales["debe"] == totales["haber"] and
                  totales["anterior_deudor"] == totales["anterior_acreedor"] and
                  totales["final_deudor"] == totales["final_acreedor"]),
        alcance=ALCANCE,
    )
