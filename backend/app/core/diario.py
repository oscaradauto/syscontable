"""Reglas conservadoras del asiento ordinario de reconocimiento de un comprobante."""
from decimal import Decimal
import hashlib
import json

from backend.app.core.cuentas_contables import identidad_documento

CERO = Decimal("0.00")


def huella_json(datos):
    return hashlib.sha256(json.dumps(datos, sort_keys=True, ensure_ascii=True,
                                     separators=(",", ":")).encode()).hexdigest()


def identidad_local(libro, comprobante):
    return identidad_documento(libro, {
        "tipo": comprobante.tipo_comprobante, "serie": comprobante.serie, "numero": comprobante.numero,
        "tipo_documento": comprobante.tipo_documento_contraparte, "contraparte": comprobante.numero_documento_contraparte,
    })


def importe(valor):
    numero = Decimal(str(valor))
    if not numero.is_finite() or numero != numero.quantize(Decimal("0.01")):
        raise ValueError("Importes con precisión no reconocida.")
    return numero.quantize(Decimal("0.01"))


def propuesta_ordinaria(comprobante, principal, contrapartida, igv_cuenta, fecha, periodo, libro):
    """No liquida impuestos, no infiere crédito fiscal, pagos ni asientos de destino."""
    venta = libro == "rvie"
    if comprobante.estado == "OBSERVADO":
        raise ValueError("Comprobante observado: resolver antes de contabilizar.")
    if comprobante.tipo_comprobante not in ("01", "03"):
        raise ValueError("Notas y otros tipos requieren tratamiento contable específico.")
    if comprobante.codigo_moneda != "PEN":
        raise ValueError("Moneda extranjera: requiere tratamiento de tipo de cambio.")
    if comprobante.periodo_tributario != periodo:
        raise ValueError("Período tributario no coincide.")
    if comprobante.tipo_operacion != ("VENTA" if venta else "COMPRA"):
        raise ValueError("Tipo de operación no coincide.")
    if fecha.strftime("%Y%m") != periodo or fecha < comprobante.fecha_emision:
        raise ValueError("Define una fecha contable del período, no anterior a la emisión.")
    if not principal or not principal.activa or not principal.imputable:
        raise ValueError("Asigna una cuenta principal activa e imputable en Comprobantes.")
    if not principal.codigo.startswith(("70",) if venta else ("60", "63")):
        raise ValueError("Cuenta principal fuera del alcance ordinario de compras, servicios o ventas.")
    if not contrapartida or not contrapartida.activa or not contrapartida.imputable or not contrapartida.codigo.startswith(("12", "13") if venta else ("42", "43")):
        raise ValueError("Selecciona una cuenta de cobro o pago comercial activa e imputable.")
    td = str(comprobante.tipo_documento_contraparte or "").lstrip("0")
    doc = comprobante.numero_documento_contraparte
    if (not venta or comprobante.tipo_comprobante == "01") and (td != "6" or not doc.isascii() or not doc.isdigit() or len(doc) != 11):
        raise ValueError("El proveedor o cliente de factura requiere RUC identificado.")
    base_g, base_e, base_i, igv, isc, trib, cargos, total = [
        importe(getattr(comprobante, k)) for k in (
            "base_gravada", "base_exonerada", "base_inafecta", "igv", "isc",
            "otros_tributos", "otros_cargos", "importe_total")
    ]
    if min(base_g, base_e, base_i, igv, isc, trib, cargos) < CERO or total <= CERO:
        raise ValueError("Signo o importe no ordinario; requiere revisión.")
    if any((isc, trib, cargos)):
        raise ValueError("ISC, otros tributos o cargos requieren desglose contable.")
    if igv and not base_g:
        raise ValueError("IGV sin base gravada; revisar.")
    if base_g and not igv:
        raise ValueError("Base gravada sin IGV; revisar.")
    base = base_g + base_e + base_i
    if not base or base + igv != total:
        raise ValueError("Base e IGV no cuadran exactamente con el total.")
    if igv:
        if not igv_cuenta or not igv_cuenta.activa or not igv_cuenta.imputable or not igv_cuenta.codigo.startswith("4011"):
            raise ValueError("Selecciona una cuenta imputable de IGV.")
        if not venta:
            if (comprobante.datos_sire or {}).get("destino_rce") in ("DGNG", "DNG"):
                raise ValueError("Destino de IGV no exclusivamente gravado; revisar.")
            if comprobante.origen == "SIRE":
                raw = (comprobante.fuente_sire or {}).get("campos")
                if not isinstance(raw, list) or len(raw) < 20:
                    raise ValueError("No se reconoce el desglose original de IGV de compras.")
                if any(importe(str(raw[i]).strip() or "0") for i in (16,17,18,19)):
                    raise ValueError("IGV de destino común o no gravado; requiere revisión contable.")
    clave = identidad_local(libro, comprobante)
    documento = {
        "comprobante_id": comprobante.id, "tipo": comprobante.tipo_comprobante,
        "serie": comprobante.serie, "numero": comprobante.numero,
        "tipo_documento": comprobante.tipo_documento_contraparte or "",
        "contraparte": comprobante.numero_documento_contraparte,
        "razon_social": comprobante.razon_social_contraparte,
        "fecha_emision": comprobante.fecha_emision.isoformat(), "periodo": periodo,
        "moneda": "PEN", "origen": comprobante.origen,
        "base_gravada": str(base_g), "base_exonerada": str(base_e), "base_inafecta": str(base_i),
        "igv": str(igv), "total": str(total),
    }

    def linea(cuenta, concepto, monto, debe):
        return {"cuenta_codigo": cuenta.codigo, "cuenta_nombre": cuenta.nombre,
                "concepto": concepto, "debe": str(monto if debe else CERO),
                "haber": str(CERO if debe else monto)}

    contrap = linea(contrapartida, "Cuenta comercial por cobrar" if venta else "Cuenta comercial por pagar", total, venta)
    principal_line = linea(principal, "Ingreso por venta" if venta else "Compra o servicio", base, not venta)
    impuesto = [linea(igv_cuenta, "IGV separado", igv, not venta)] if igv else []
    lineas = [contrap, principal_line, *impuesto] if venta else [principal_line, *impuesto, contrap]
    for orden, item in enumerate(lineas, 1):
        item["orden"] = orden
    if len({l["cuenta_codigo"] for l in lineas}) != len(lineas):
        raise ValueError("Las cuentas del asiento deben ser diferentes.")
    if sum(Decimal(l["debe"]) for l in lineas) != total or sum(Decimal(l["haber"]) for l in lineas) != total:
        raise ValueError("El asiento no está cuadrado.")
    return {
        "periodo": periodo, "fecha_contable": fecha.isoformat(), "tipo_operacion": comprobante.tipo_operacion,
        "glosa": f"{'Venta' if venta else 'Compra'} {comprobante.tipo_comprobante} {comprobante.serie}-{comprobante.numero}",
        "total": str(total), "identidad_clasificacion": huella_json(clave),
        "documento": documento, "lineas": lineas,
    }
