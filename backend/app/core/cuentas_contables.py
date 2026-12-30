"""Identidad de clasificación contable compartida por SIRE y comprobantes locales."""
import re
from collections import Counter


def identidad_documento(libro, datos):
    """No usar CAR ni posición de fila: pueden cambiar entre propuesta y registro."""
    def campo(k):
        return str(datos.get(k) or "").strip().upper()

    tipo, serie, numero = campo("tipo"), campo("serie"), campo("numero")
    final = campo("numero_final")
    if libro not in ("rvie", "rce"):
        raise ValueError("Libro no válido.")
    if (not re.fullmatch(r"[0-9]{2}", tipo)
            or not re.fullmatch(r"[A-Z0-9-]{0,20}", serie)
            or not re.fullmatch(r"[A-Z0-9-]{1,20}", numero)):
        raise ValueError("Identidad del comprobante incompleta o no reconocida.")
    if numero.isdigit():
        numero = numero.lstrip("0") or "0"
    if final and (final.lstrip("0") or "0") != (numero.lstrip("0") or "0"):
        raise ValueError("No se asignan cuentas a rangos de comprobantes.")
    td, doc = "", ""
    if libro == "rce":
        td, doc = campo("tipo_documento"), campo("contraparte")
        if (not re.fullmatch(r"[0-9A-Z]{1,2}", td)
                or not re.fullmatch(r"[0-9A-Z-]{1,15}", doc)):
            raise ValueError("Identifica al proveedor antes de asignar la cuenta.")
        if td.isdigit():
            td = td.lstrip("0") or "0"
        if td == "6" and not re.fullmatch(r"[0-9]{11}", doc):
            raise ValueError("El RUC del proveedor debe tener 11 dígitos.")
    return tipo, serie, numero, td, doc


def documento_desde_identidad(key):
    return dict(zip(("tipo", "serie", "numero", "tipo_documento", "contraparte"), key))


def identidades_elegibles(libro, documentos):
    """Solo identidades individuales e inequívocas en la consulta actual."""
    keys = []
    for d in documentos:
        try:
            keys.append(identidad_documento(libro, d))
        except ValueError:
            keys.append(None)
    # Un rango puede colisionar con otra fila aun si esta última parece individual.
    # Para la identidad inicial contamos también los rangos que no son asignables.
    agrupados = []
    for d, key in zip(documentos, keys):
        if key is None and d.get("numero_final"):
            try:
                agrupados.append(identidad_documento(libro, dict(d, numero_final="")))
            except ValueError:
                pass
    totals = Counter(keys + agrupados)
    return [k if k is not None and totals[k] == 1 else None for k in keys]
