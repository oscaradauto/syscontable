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
MAX_DOCUMENTOS = 100  # Límite conservador de Syscontable, no cuota oficial SUNAT.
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


def lote_desde_sire(consulta, indices):
    """Convertir únicamente filas individuales con emisor e importe verificables."""
    from backend.app.core.cuentas_contables import identidades_elegibles
    if consulta.libro not in ("rvie", "rce") or not consulta.documentos:
        raise ValueError("No hay comprobantes interpretados de SIRE.")
    indices = sorted(set(indices))
    if not indices or any(i < 0 or i >= len(consulta.documentos) for i in indices):
        raise ValueError("Selecciona comprobantes de la consulta.")
    claves = identidades_elegibles(consulta.libro, consulta.documentos)
    filas, omitidos, vistos = [], [], set()
    for i in indices:
        d = consulta.documentos[i]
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
            filas.append(datos)
        except ValueError as exc:
            omitidos.append((i + 1, str(exc)))
    if len(filas) > MAX_DOCUMENTOS:
        raise ValueError(f"Hay {len(filas)} comprobantes válidos. Selecciona hasta {MAX_DOCUMENTOS} por lote.")
    return filas, omitidos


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
