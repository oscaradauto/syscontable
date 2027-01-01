"""Lector de planes CSV personalizados; sin catálogo precargado."""
import csv
from io import StringIO
import re

COLUMNAS = ("codigo", "nombre", "imputable", "activa")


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
