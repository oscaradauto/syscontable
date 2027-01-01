"""Importación local de descripciones UBL; no consulta SUNAT ni valida firmas."""
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile, BadZipFile, is_zipfile
from xml.etree import ElementTree as ET
from datetime import date
import re

from backend.app.core.cuentas_contables import identidades_elegibles

NS = {
    "cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2",
    "cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2",
}
RAICES = {
    "Invoice": ("InvoiceLine", None),
    "CreditNote": ("CreditNoteLine", "07"),
    "DebitNote": ("DebitNoteLine", "08"),
}
MAX_XML = 4 * 1024 * 1024
MAX_LOTE = 100 * 1024 * 1024
MAX_ARCHIVOS = 5000
MAX_ZIP_ENTRADAS = 10000
MAX_CONCEPTO = 32767  # límite de texto por celda de Excel


class _SinDTD(ET.TreeBuilder):
    def doctype(self, *_):
        raise ValueError("XML con DTD no admitido.")


def _texto(nodo, ruta):
    return (nodo.findtext(ruta, default="", namespaces=NS) or "").strip()


def _identificacion(raiz, rol):
    """UBL 2.1 PartyIdentification y alternativa UBL 2.0 explícita."""
    parte = raiz.find("cac:" + rol, NS)
    if parte is None:
        raise ValueError("Identificación de emisor/receptor ausente.")
    ids = [(str(n.text or "").strip().upper(), str(n.get("schemeID") or "").strip())
           for n in parte.findall("cac:Party/cac:PartyIdentification/cbc:ID", NS)]
    anterior = _texto(parte, "cbc:CustomerAssignedAccountID")
    if anterior:
        ids.append((anterior.upper(), _texto(parte, "cbc:AdditionalAccountID")))
    valores = {v for v, _ in ids if v}
    tipos = {t for v, t in ids if v and t}
    if len(valores) != 1 or len(tipos) > 1:
        raise ValueError("Identificación de emisor/receptor ambigua o incompleta.")
    return valores.pop(), next(iter(tipos), "")


def leer_comprobante_xml(contenido):
    """Extrae únicamente las descripciones de los ítems de un comprobante UBL."""
    if not isinstance(contenido, bytes) or not contenido or len(contenido) > MAX_XML:
        raise ValueError("XML vacío o demasiado grande.")
    # DTD/ENTITY no se admiten, incluso con UTF-16/32. Nunca resolver recursos externos.
    inspeccion = contenido.replace(b"\x00", b"").upper()
    if b"<!DOCTYPE" in inspeccion or b"<!ENTITY" in inspeccion:
        raise ValueError("XML con DTD o entidades no admitido.")
    try:
        raiz = ET.fromstring(contenido, parser=ET.XMLParser(target=_SinDTD()))
    except (ET.ParseError, LookupError, UnicodeError) as exc:
        raise ValueError("XML no reconocido.") from exc
    for nombre, (linea, tipo) in RAICES.items():
        if raiz.tag == "{urn:oasis:names:specification:ubl:schema:xsd:" + nombre + "-2}" + nombre:
            break
    else:
        raise ValueError("No es una factura, boleta o nota UBL.")
    if tipo is None:
        tipo = _texto(raiz, "cbc:InvoiceTypeCode")
        if tipo not in ("01", "03"):
            raise ValueError("Tipo de factura o boleta no reconocido.")
    emisor, tipo_emisor = _identificacion(raiz, "AccountingSupplierParty")
    receptor, tipo_receptor = _identificacion(raiz, "AccountingCustomerParty")
    if not re.fullmatch(r"[0-9]{11}", emisor) or tipo_emisor not in ("", "6"):
        raise ValueError("RUC del emisor no reconocido.")
    n = re.fullmatch(r"([A-Z0-9]{1,20})-([0-9]{1,20})", _texto(raiz, "cbc:ID").upper())
    if n is None or not int(n[2]):
        raise ValueError("Serie o número del XML no reconocido.")
    try:
        emision = date.fromisoformat(_texto(raiz, "cbc:IssueDate")).isoformat()
    except ValueError as exc:
        raise ValueError("Fecha de emisión XML no reconocida.") from exc
    descripciones = []
    for item in raiz.findall(f"cac:{linea}/cac:Item/cbc:Description", NS):
        descripcion = " ".join("".join(item.itertext()).split())
        if descripcion:
            descripciones.append(descripcion)
    concepto = " | ".join(dict.fromkeys(descripciones))
    if len(concepto) > MAX_CONCEPTO:
        raise ValueError("Las descripciones exceden el límite de una celda.")
    return (emisor, tipo, n[1], str(int(n[2])), emision), receptor, tipo_receptor, concepto


@dataclass
class ResultadoConceptos:
    conceptos: dict = field(default_factory=dict)
    xml_leidos: int = 0
    ajenos: int = 0
    invalidos: int = 0
    sin_descripcion: int = 0
    repetidos: int = 0
    conflictos: int = 0
    filas_sin_descripcion: set = field(default_factory=set)
    filas_en_conflicto: set = field(default_factory=set)

    def resumen(self):
        if not self.xml_leidos and not self.invalidos:
            return "No se encontraron archivos XML de comprobantes."
        return (f"{len(self.conceptos)} conceptos vinculados · {self.xml_leidos} XML revisados"
                f" · {self.ajenos} sin coincidencia · {self.sin_descripcion} sin descripción"
                f" · {self.invalidos} no reconocidos · {self.repetidos} repetidos"
                f" · {self.conflictos} conflictos")


def _candidatos(consulta):
    salida = {}
    docs = consulta.documentos or []
    identidades = identidades_elegibles(consulta.libro, docs)
    for i, (d, key) in enumerate(zip(docs, identidades)):
        if key is None:
            continue
        tipo, serie, numero, _, _ = key
        if not numero.isdigit() or not int(numero):
            continue
        emisor = consulta.ruc if consulta.libro == "rvie" else str(d.get("contraparte") or "")
        receptor = consulta.ruc if consulta.libro == "rce" else str(d.get("contraparte") or "")
        td = "6" if consulta.libro == "rce" else str(d.get("tipo_documento") or "").lstrip("0")
        if consulta.libro == "rce" and str(d.get("tipo_documento") or "").lstrip("0") != "6":
            continue
        if not re.fullmatch(r"[0-9]{11}", emisor) or not receptor:
            continue
        clave = (emisor, tipo, serie, str(int(numero)), str(d.get("fecha_emision") or ""))
        salida.setdefault(clave, []).append((i, receptor.strip().upper(), td))
    return salida


def _analizar(consulta, origenes):
    """El resultado se aplica solo al terminar; una carga no modifica los originales."""
    resultado = ResultadoConceptos()
    candidatos = _candidatos(consulta)
    conflictos = set()
    total = 0
    cantidad = 0

    def leer(data, profundidad=0, archivo_zip=False):
        nonlocal total, cantidad
        if archivo_zip:
            if profundidad > 2:
                resultado.invalidos += 1
                return
            try:
                with ZipFile(BytesIO(data)) as z:
                    entradas = z.infolist()
                    if len(entradas) > MAX_ZIP_ENTRADAS:
                        raise ValueError("ZIP con demasiadas entradas.")
                    for info in entradas:
                        sufijo = Path(info.filename).suffix.lower()
                        if info.is_dir() or sufijo not in (".xml", ".zip"):
                            continue
                        limite = MAX_XML if sufijo == ".xml" else MAX_LOTE
                        if info.file_size > limite or total + info.file_size > MAX_LOTE:
                            raise ValueError("La carga de XML excede los límites de tamaño.")
                        with z.open(info) as f:
                            parte = f.read(info.file_size + 1)
                        if len(parte) != info.file_size:
                            raise ValueError("Contenido ZIP no reconocido.")
                        # Contar también el ZIP intermedio para acotar descompresión anidada.
                        if sufijo == ".zip":
                            total += len(parte)
                        leer(parte, profundidad + 1, sufijo == ".zip")
            except (BadZipFile, RuntimeError, OSError, NotImplementedError) as exc:
                raise ValueError("No se pudo leer un ZIP de comprobantes.") from exc
            return
        cantidad += 1
        total += len(data)
        if cantidad > MAX_ARCHIVOS or total > MAX_LOTE:
            raise ValueError(f"Carga hasta {MAX_ARCHIVOS} XML y 100 MB por operación.")
        resultado.xml_leidos += 1
        try:
            clave, receptor, td, concepto = leer_comprobante_xml(data)
        except ValueError:
            resultado.invalidos += 1
            return
        opciones = [(i, doc, tipo) for i, doc, tipo in candidatos.get(clave, ())
                    if doc == receptor and (not td or not tipo or td.lstrip("0") == tipo)]
        if len(opciones) != 1:
            resultado.ajenos += 1
            return
        i = opciones[0][0]
        if not concepto:
            resultado.sin_descripcion += 1
            resultado.filas_sin_descripcion.add(i)
            return
        anterior = resultado.conceptos.get(i) or consulta.documentos[i].get("concepto") or ""
        if i in conflictos:
            resultado.conflictos += 1
        elif anterior and anterior != concepto:
            conflictos.add(i)
            resultado.filas_en_conflicto.add(i)
            resultado.conceptos.pop(i, None)
            resultado.conflictos += 1
        elif anterior == concepto:
            resultado.repetidos += 1
        else:
            resultado.conceptos[i] = concepto

    bytes_entrada = 0
    for data, es_zip in origenes:
        bytes_entrada += len(data)
        if bytes_entrada > MAX_LOTE:
            raise ValueError("La selección de archivos supera 100 MB.")
        leer(data, archivo_zip=es_zip)
    return resultado


def analizar_xml_archivos(consulta, rutas):
    """Lee XML/ZIP seleccionados, sin extraer archivos a disco."""
    def origenes():
        if len(rutas) > MAX_ARCHIVOS:
            raise ValueError(f"Selecciona hasta {MAX_ARCHIVOS} archivos por carga.")
        for ruta in rutas:
            p = Path(ruta)
            sufijo = p.suffix.lower()
            if sufijo not in (".xml", ".zip"):
                raise ValueError("Selecciona archivos XML o ZIP.")
            limite = MAX_XML if sufijo == ".xml" else MAX_LOTE
            with p.open("rb") as f:
                data = f.read(limite + 1)
            if not data or len(data) > limite:
                raise ValueError("Archivo vacío o demasiado grande.")
            yield data, sufijo == ".zip"
    return _analizar(consulta, origenes())


def analizar_xml_paquete(consulta):
    """Si la descarga trae XML UBL, vincularlos sin modificar el ZIP original."""
    paquete = consulta.paquete
    if not paquete or not is_zipfile(BytesIO(paquete)):
        return ResultadoConceptos()
    return _analizar(consulta, ((paquete, True),))


def aplicar_conceptos(consulta, resultado):
    for i in resultado.filas_sin_descripcion:
        fila = consulta.documentos[i]
        if not fila.get("concepto") and fila.get("concepto_estado") != "CONFLICTO":
            fila["concepto_estado"] = "SIN_DESCRIPCION"
    for i in resultado.filas_en_conflicto:
        fila = consulta.documentos[i]
        if not fila.get("concepto"):
            fila["concepto_estado"] = "CONFLICTO"
    for i, concepto in resultado.conceptos.items():
        consulta.documentos[i]["concepto"] = concepto
        consulta.documentos[i].pop("concepto_estado", None)


def estado_concepto(fila):
    """Distingue un XML todavía no vinculado de uno leído sin descripción."""
    if fila.get("concepto"):
        return "VINCULADO"
    return fila.get("concepto_estado") or "PENDIENTE"
