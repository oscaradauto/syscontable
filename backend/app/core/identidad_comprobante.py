"""Identidad local de un documento; independiente del período y origen."""
import hashlib
import json


def clave_comprobante(operacion, tipo, serie, numero, contraparte):
    def normalizar(v):
        return str(v or "").strip().upper()
    numero = normalizar(numero)
    if numero.isdigit():
        numero = numero.lstrip("0") or "0"
    clave = (normalizar(operacion), normalizar(tipo), normalizar(serie), numero)
    # Conservador cuando falta el tipo de documento del proveedor: no crear
    # otra compra con el mismo identificador solamente por ese dato faltante.
    return clave + (normalizar(contraparte),) if clave[0] == "COMPRA" else clave


def huella_clave(clave):
    return hashlib.sha256(json.dumps(clave, ensure_ascii=True, separators=(",", ":")).encode()).hexdigest()


def clave_datos(datos):
    return clave_comprobante(datos.tipo_operacion, datos.tipo_comprobante, datos.serie,
                             datos.numero, datos.numero_documento_contraparte)
