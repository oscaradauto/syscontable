"""Contrato de consulta integrada CPE (sin dependencias del backend ni de Qt).

Manual SUNAT, sección C y anexo de estados. No determina el derecho a crédito
fiscal ni emite/anula comprobantes.
"""
import re
from datetime import datetime
from decimal import Decimal

TIPOS_CPE = {"01": "Factura", "03": "Boleta", "07": "Nota de crédito", "08": "Nota de débito"}
ESTADOS_CP = {"0": "No existe", "1": "Aceptado", "2": "Anulado",
              "3": "Autorizado", "4": "No autorizado"}
ESTADOS_RUC = {"00": "Activo", "01": "Baja provisional", "02": "Baja provisional por oficio",
               "03": "Suspensión temporal", "10": "Baja definitiva", "11": "Baja de oficio",
               "22": "Inhabilitado (ventanilla única)"}
CONDICIONES_RUC = {"00": "Habido", "09": "Pendiente", "11": "Por verificar",
                   "12": "No habido", "20": "No hallado"}


def validar_ruc(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{11}", value.strip()):
        raise ValueError("El RUC emisor debe contener 11 dígitos.")
    return value.strip()


def validar_tipo(value):
    if not isinstance(value, str) or value not in TIPOS_CPE:
        raise ValueError("Selecciona factura, boleta, nota de crédito o nota de débito.")
    return value


def validar_serie(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9]{4}", value.strip()):
        raise ValueError("La serie debe contener 4 caracteres alfanuméricos.")
    return value.strip().upper()


def validar_numero(value):
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise ValueError("El correlativo debe ser un número entero de hasta 8 dígitos.")
    number = str(value).strip()
    if not re.fullmatch(r"[0-9]{1,8}", number) or int(number) == 0:
        raise ValueError("El correlativo debe estar entre 1 y 99999999 (hasta 8 dígitos).")
    return int(number)


def validar_fecha(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{2}/[0-9]{2}/[0-9]{4}", value.strip()):
        raise ValueError("La fecha de emisión debe tener el formato dd/mm/aaaa.")
    value = value.strip()
    try:
        datetime.strptime(value, "%d/%m/%Y")
    except ValueError:
        raise ValueError("La fecha de emisión no es válida.") from None
    return value


def validar_monto(value):
    # Se usa decimal en texto para conservar los céntimos, como en el ejemplo
    # oficial. No se convierte una NC/ND contable ni se redondea automáticamente.
    if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        raise ValueError("Ingresa el importe total del CPE tal como aparece en el documento.")
    amount = str(value).strip().replace(",", ".")
    if not re.fullmatch(r"[0-9]{1,8}(?:\.[0-9]{1,2})?", amount):
        raise ValueError("El importe debe ser no negativo, con hasta 8 enteros y 2 decimales, sin separador de miles.")
    return format(Decimal(amount), ".2f")


def preparar_consulta_cpe(ruc, tipo, serie, numero, fecha, monto):
    return {"numRuc": validar_ruc(ruc), "codComp": validar_tipo(tipo),
            "numeroSerie": validar_serie(serie), "numero": validar_numero(numero),
            "fechaEmision": validar_fecha(fecha), "monto": validar_monto(monto)}


def _codigo(value, width=1):
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        return None
    value = str(value).strip()
    if not re.fullmatch(r"[0-9]{1,8}", value):
        return None
    return value.zfill(width)


def _texto(value, token="", max_length=600):
    if not isinstance(value, str):
        return ""
    if token:
        value = value.replace(token, "[oculto]")
    return " ".join(value.split())[:max_length]


def normalizar_respuesta_cpe(result, token=""):
    """Conservar únicamente el contrato oficial; nunca reenviar el JSON bruto."""
    if not isinstance(result, dict) or type(result.get("success")) is not bool:
        raise ValueError("SUNAT devolvió una respuesta CPE incompleta o no reconocida.")
    success = result["success"]
    response = {"success": success, "message": _texto(result.get("message"), token)}
    if not success:
        raw_code = result.get("errorCode")
        if isinstance(raw_code, (str, int)) and not isinstance(raw_code, bool):
            code = _texto(str(raw_code), token, 80)
            if code:
                response["errorCode"] = code
        return response
    data = result.get("data")
    if not isinstance(data, dict) or _codigo(data.get("estadoCp")) is None:
        raise ValueError("SUNAT no devolvió el estado del comprobante.")
    observations = data.get("observaciones", data.get("Observaciones", []))
    if observations is None:
        observations = []
    if not isinstance(observations, list) or any(not isinstance(item, str) for item in observations):
        raise ValueError("SUNAT devolvió observaciones CPE en un formato no reconocido.")
    response["data"] = {
        "estadoCp": _codigo(data.get("estadoCp")),
        "estadoRuc": _codigo(data.get("estadoRuc"), 2),
        "condDomiRuc": _codigo(data.get("condDomiRuc"), 2),
        "observaciones": [_texto(item, token) for item in observations[:50] if item.strip()],
    }
    if len(observations) > 50:
        response["data"]["observaciones"].append("SUNAT devolvió más observaciones; no se muestran todas.")
    return response


def etiqueta_estado(codes, code):
    if code is None:
        return "No informado"
    return f"{codes.get(code, 'Código no reconocido')} ({code})"
