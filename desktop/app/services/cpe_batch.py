"""Carga y consulta de lotes CPE: solo lectura, sin guardar comprobantes."""
import csv
import io
import re
from datetime import date
from pathlib import Path

from backend.app.core.cpe import (
    ESTADOS_CP, ESTADOS_RUC, CONDICIONES_RUC,
    etiqueta_estado, normalizar_respuesta_cpe, preparar_consulta_cpe,
)
from desktop.app.services.sunat_api_client import SunatApiError

CAMPOS = ("ruc_emisor", "tipo", "serie", "numero", "fecha_emision", "importe_total")
KEYS = ("numRuc", "codComp", "numeroSerie", "numero", "fechaEmision", "monto")
COLUMNAS_RESULTADO = ("consulta", "comprobante", "estado_ruc", "domicilio", "observaciones")
MAX_DOCUMENTOS = 100  # Tamaño del lote interno y límite de CSV; no cuota oficial SUNAT.
MAX_BYTES = 256 * 1024
PAUSA_SEGUNDOS = 1.0
PENDIENTE = ("Pendiente", "", "", "", "")


def _fecha_lote(value):
    """Normaliza fechas de Excel/CSV antes de usar el validador CPE."""
    value = value.strip()
    if re.fullmatch(r"[0-9]{8}", value):
        return f"{value[:2]}/{value[2:4]}/{value[4:]}"
    if re.fullmatch(r"[0-9]{1,2}/[0-9]{1,2}/[0-9]{4}", value):
        dia, mes, anio = value.split("/")
        return f"{dia.zfill(2)}/{mes.zfill(2)}/{anio}"
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        try:
            return date.fromisoformat(value).strftime("%d/%m/%Y")
        except ValueError:
            pass
    return value


def leer_lote(texto):
    """Analiza CSV (coma/punto y coma) o TSV pegado de Excel, sin llamadas de red."""
    if not isinstance(texto, str) or len(texto) > MAX_BYTES:
        raise ValueError("Archivo o texto CPE demasiado grande.")
    if len(texto.encode("utf-8")) > MAX_BYTES:
        raise ValueError("Archivo o texto CPE demasiado grande.")
    texto = texto.lstrip("\ufeff")
    formato = None
    try:
        for separador in (";", ",", "\t"):
            lector = csv.reader(io.StringIO(texto, newline=""), delimiter=separador, strict=True)
            try:
                encabezados = next(lector, [])
            except csv.Error:
                continue
            if tuple(c.strip().lower() for c in encabezados) == CAMPOS:
                formato = lector
                break
        if formato is None:
            raise ValueError("Usa los encabezados de la plantilla CSV CPE, en el mismo orden.")
        filas = []
        identidades = set()
        for columnas in formato:
            linea = formato.line_num
            if not columnas or all(not celda.strip() for celda in columnas):
                continue
            if len(filas) >= MAX_DOCUMENTOS:
                raise ValueError(f"Máximo {MAX_DOCUMENTOS} comprobantes por lote.")
            if len(columnas) != len(CAMPOS):
                raise ValueError(f"Fila {linea}: se requieren los seis campos de la plantilla.")
            ruc, tipo, serie, numero, fecha, monto = (celda.strip() for celda in columnas)
            if tipo in ("1", "3", "7", "8"):
                tipo = tipo.zfill(2)
            try:
                datos = preparar_consulta_cpe(ruc, tipo, serie, numero, _fecha_lote(fecha), monto)
            except ValueError as error:
                raise ValueError(f"Fila {linea}: {error}") from None
            identidad = tuple(datos[k] for k in KEYS[:4])
            if identidad in identidades:
                raise ValueError(f"Fila {linea}: comprobante duplicado en el lote.")
            identidades.add(identidad)
            filas.append(datos)
        if not filas:
            raise ValueError("Agrega al menos un comprobante a la plantilla.")
        return filas
    except csv.Error:
        raise ValueError("CSV inválido. Revisa los separadores y las comillas.") from None


def analizar_carga_sire(consulta):
    """Clasifica todas las filas conservando sus índices de origen y motivos."""
    from backend.app.core.cuentas_contables import identidades_elegibles
    from backend.app.core.sire_texto import MAX_FILAS
    if consulta.libro not in ("rvie", "rce"):
        raise ValueError("Libro SIRE no reconocido.")
    documentos = consulta.documentos or []
    if len(documentos) > MAX_FILAS:
        raise ValueError(f"La descarga excede el máximo local de {MAX_FILAS} comprobantes.")
    claves = identidades_elegibles(consulta.libro, documentos)
    aptos, omitidos, vistos = {}, {}, set()
    for i, d in enumerate(documentos):
        try:
            if claves[i] is None:
                raise ValueError("Identidad ambigua o rango de comprobantes.")
            if d.get("moneda") != "PEN":
                raise ValueError("Moneda distinta de PEN; verifica el importe original.")
            if consulta.libro == "rce" and str(d.get("tipo_documento", "")).lstrip("0") != "6":
                raise ValueError("El proveedor no está identificado por RUC.")
            emisor = consulta.ruc if consulta.libro == "rvie" else d.get("contraparte")
            datos = preparar_consulta_cpe(str(emisor or ""), str(d.get("tipo") or ""),
                str(d.get("serie") or ""), str(d.get("numero") or "").lstrip("0"),
                _fecha_lote(str(d.get("fecha_emision") or "")), d.get("total"))
            key = tuple(datos[k] for k in KEYS[:4])
            if key in vistos:
                raise ValueError("Comprobante duplicado.")
            vistos.add(key)
            aptos[i] = datos
        except ValueError as exc:
            omitidos[i] = str(exc)
    return aptos, omitidos


def lote_desde_sire(consulta, indices):
    """Permite seleccionar todo el período sin limitarlo al tamaño de un lote."""
    if not consulta.documentos:
        raise ValueError("No hay comprobantes interpretados de SIRE.")
    indices = sorted(set(indices))
    if not indices or any(i < 0 or i >= len(consulta.documentos) for i in indices):
        raise ValueError("Selecciona comprobantes de la consulta.")
    aptos, omitidos = analizar_carga_sire(consulta)
    return ([aptos[i] for i in indices if i in aptos],
            [(i+1, omitidos[i]) for i in indices if i in omitidos])


def dividir_lotes(trabajos):
    """Particiones ordenadas de hasta 100, sin perder filas ni duplicarlas."""
    return [trabajos[i:i+MAX_DOCUMENTOS] for i in range(0, len(trabajos), MAX_DOCUMENTOS)]


def cargar_archivo_lote(path):
    with Path(path).open("rb") as archivo:
        contenido = archivo.read(MAX_BYTES + 1)
    if len(contenido) > MAX_BYTES:
        raise ValueError("Archivo CPE demasiado grande.")
    try:
        return leer_lote(contenido.decode("utf-8-sig"))
    except UnicodeDecodeError:
        raise ValueError("Guarda el archivo como CSV UTF-8 desde Excel.") from None


def _celda_csv(value):
    """Neutraliza fórmulas que podrían venir de mensajes remotos o celdas."""
    value = str(value)
    if value.startswith(("\t", "\r", "\n")) or value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def guardar_plantilla(path):
    with Path(path).open("w", encoding="utf-8-sig", newline="") as archivo:
        csv.writer(archivo, delimiter=";").writerow(CAMPOS)


def guardar_resultados(path, filas, resultados):
    if len(filas) != len(resultados):
        raise ValueError("El lote y sus resultados no tienen igual número de filas.")
    with Path(path).open("w", encoding="utf-8-sig", newline="") as archivo:
        writer = csv.writer(archivo, delimiter=";")
        writer.writerow((*CAMPOS, *COLUMNAS_RESULTADO))
        for datos, resultado in zip(filas, resultados):
            writer.writerow([_celda_csv(valor) for valor in (
                *(datos[k] for k in KEYS), *resultado)])


def describir_resultado(result):
    result = normalizar_respuesta_cpe(result)
    if not result["success"]:
        codigo = result.get("errorCode")
        mensaje = (f"Código {codigo}. " if codigo else "") + result["message"]
        return ("No completada", "", "", "", mensaje.strip())
    data = result["data"]
    return ("Completada", etiqueta_estado(ESTADOS_CP, data["estadoCp"]),
            etiqueta_estado(ESTADOS_RUC, data["estadoRuc"]),
            etiqueta_estado(CONDICIONES_RUC, data["condDomiRuc"]),
            " | ".join(data["observaciones"]) or "Sin observaciones")


def consultar_lote(api, empresa_id, trabajos, cancelar, informar):
    """Una petición por vez. Ante un fallo técnico, conserva filas pendientes."""
    for indice, (fila, datos) in enumerate(trabajos):
        if cancelar.is_set() or (indice and cancelar.wait(PAUSA_SEGUNDOS)):
            return "cancelado"
        try:
            resultado = describir_resultado(api.consultar_validez_cpe(empresa_id, datos))
        except (SunatApiError, ValueError) as error:
            informar(fila, ("Error de consulta", "", "", "", str(error)[:500]))
            return "error"
        except Exception:
            informar(fila, ("Error de consulta", "", "", "", "No se pudo completar la consulta."))
            return "error"
        informar(fila, resultado)
    return "completado"


def consultar_lotes(api, empresa_id, trabajos, cancelar, informar, informar_lote):
    """Continúa automáticamente, una sola consulta a la vez, sin saltarse la pausa."""
    lotes = dividir_lotes(trabajos)
    for numero, lote in enumerate(lotes, 1):
        if cancelar.is_set() or (numero > 1 and cancelar.wait(PAUSA_SEGUNDOS)):
            return "cancelado"
        informar_lote(numero, len(lotes), len(lote))
        estado = consultar_lote(api, empresa_id, lote, cancelar, informar)
        if estado != "completado":
            return estado
    return "completado"
