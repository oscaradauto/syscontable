"""Lectura de propuestas SIRE y comparación local, sin mutaciones tributarias.

Los TXT siguen los campos iniciales de los anexos 2 (RVIE) y 8 (RCE).
No se consideran importes de moneda extranjera, rangos ni coincidencias
ambiguas como conciliados automáticamente.
"""
from base64 import b64encode
from collections import Counter, defaultdict
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from io import BytesIO
import re
import requests
from zipfile import BadZipFile, ZipFile, is_zipfile

from sqlalchemy import select

from backend.app.models.comprobante import Comprobante
from backend.app.services.sunat_api_service import SunatApiError, SunatApiService, validar_consulta_sire

MAX_ARCHIVO = 20 * 1024 * 1024
MAX_FILAS = 20000
MAX_LOCAL = 100000
LIBROS = {"rvie": "140000", "rce": "080000"}
ESTADOS = ("COINCIDE", "DIFERENTE", "SOLO_SUNAT", "SOLO_LOCAL", "REVISAR")
BASE = "https://api-sire.sunat.gob.pe/v1/contribuyente/migeigv/libros"
MASIVO = f"{BASE}/rvierce/gestionprocesosmasivos/web/masivo"


def validar_periodo(periodo):
    if not isinstance(periodo, str) or not re.fullmatch(r"[0-9]{6}", periodo):
        raise ValueError("Selecciona un período AAAAMM válido.")
    try:
        return date(int(periodo[:4]), int(periodo[4:]), 1)
    except ValueError as exc:
        raise ValueError("Selecciona un período AAAAMM válido.") from exc


def validar_ticket(ticket):
    # El manual incluye ejemplos con 12, 14 y 15 caracteres.
    if not isinstance(ticket, str) or not re.fullmatch(r"[0-9]{10,20}", ticket):
        raise ValueError("Ingresa el número de ticket entregado por SUNAT.")
    return ticket


def _partes(contenido):
    if not contenido or len(contenido) > MAX_ARCHIVO:
        raise ValueError("El archivo está vacío o excede 20 MB.")
    if not is_zipfile(BytesIO(contenido)):
        if contenido.startswith(b"PK"):
            raise ValueError("El ZIP está dañado.")
        yield contenido
        return
    try:
        with ZipFile(BytesIO(contenido)) as z:
            files = [x for x in z.infolist() if not x.is_dir()]
            if not files or len(files) > 100 or sum(x.file_size for x in files) > MAX_ARCHIVO:
                raise ValueError("El ZIP está vacío o supera el límite de archivos/tamaño descomprimido.")
            for entry in files:
                if not entry.filename.lower().endswith(".txt"):
                    raise ValueError("El ZIP debe contener solo archivos TXT de propuesta SIRE.")
                # No extraer al disco; conservar límites incluso para ZIP comprimidos.
                with z.open(entry) as f:
                    data = f.read(MAX_ARCHIVO + 1)
                if len(data) > MAX_ARCHIVO:
                    raise ValueError("Un TXT supera el límite permitido.")
                yield data
    except (BadZipFile, RuntimeError, NotImplementedError, OSError) as exc:
        raise ValueError("No se pudo abrir el ZIP de SUNAT.") from exc


def _importe(texto, opcional=False):
    if not texto and opcional:
        return None
    try:
        # TXT oficial: decimal con punto, sin separadores de miles.
        if not re.fullmatch(r"[+-]?\s*\d{1,12}(?:\.\d{1,2})?", texto):
            raise InvalidOperation()
        valor = Decimal(texto.replace(" ", ""))
        return str(valor.quantize(Decimal("0.01")))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError("Importe inválido o formato distinto al TXT SIRE.") from exc


def _fecha(texto):
    for fmt in ("%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(texto, fmt).date().isoformat()
        except ValueError:
            pass
    raise ValueError("Fecha de emisión no reconocida.")


def _cabecera(cols):
    # Una cabecera oficial debe contener RUC, período y columnas de documentos,
    # no se descarta una primera fila arbitraria.
    return (len(cols) >= 26 and "ruc" in cols[0].casefold()
            and "period" in cols[2].casefold().replace("í", "i")
            and "car" in cols[3].casefold())


def leer_propuesta(archivos, libro, periodo, ruc):
    validar_periodo(periodo)
    if libro not in LIBROS:
        raise ValueError("Libro SIRE no válido.")
    docs = []
    peso = descomprimido = 0
    for contenido in archivos:
        peso += len(contenido)
        if peso > MAX_ARCHIVO:
            raise ValueError("La propuesta supera 20 MB.")
        for data in _partes(contenido):
            descomprimido += len(data)
            if descomprimido > MAX_ARCHIVO:
                raise ValueError("La propuesta descomprimida supera 20 MB.")
            try:
                texto = data.decode("utf-8-sig")
            except UnicodeDecodeError:
                texto = data.decode("cp1252", errors="strict")
            if "\x00" in texto:
                raise ValueError("Se esperaba un TXT de SUNAT, no un archivo binario.")
            filas = [linea for linea in texto.splitlines() if linea.strip()]
            if not filas:
                raise ValueError("SUNAT entregó un TXT vacío; no se puede confirmar que no existan comprobantes.")
            for i, linea in enumerate(filas, 1):
                c = [v.strip() for v in linea.split("|")]
                if i == 1 and _cabecera(c):
                    continue
                try:
                    rvie = libro == "rvie"
                    if len(c) < (27 if rvie else 26):
                        raise ValueError("Cantidad de columnas insuficiente.")
                    if c[0] != ruc or c[2] != periodo:
                        raise ValueError("El RUC o período del archivo no coincide con la selección.")
                    if not re.fullmatch(r"\d{2}", c[6]):
                        raise ValueError("Tipo de comprobante inválido.")
                    moneda = c[26 if rvie else 25].upper()
                    if moneda and not re.fullmatch(r"[A-Z]{3}", moneda):
                        raise ValueError("Código de moneda inválido.")
                    doc = {
                        "car": c[3], "fecha_emision": _fecha(c[4]) if c[4] else "",
                        "tipo": c[6], "serie": c[7], "numero": c[8 if rvie else 9],
                        "numero_final": c[9 if rvie else 10],
                        "tipo_documento": c[10 if rvie else 11],
                        "contraparte": c[11 if rvie else 12],
                        "razon_social": c[12 if rvie else 13], "moneda": moneda,
                        "total": _importe(c[25 if rvie else 24], opcional=True),
                        "base": None, "igv": None, "observaciones": [],
                        "campos_txt": c,
                    }
                    if rvie:
                        doc["base"] = _importe(c[14], opcional=True)
                        doc["igv"] = _importe(c[16], opcional=True)
                        if any(Decimal(_importe(c[j], True) or "0") != 0 for j in (15, 17)):
                            doc["observaciones"].append("Descuentos RVIE: verificar bases e IGV manualmente.")
                    else:
                        for key, indices in (("base", (14, 16, 18)), ("igv", (15, 17, 19))):
                            values = [_importe(c[j], True) for j in indices]
                            if any(v is not None for v in values):
                                doc[key] = str(sum((Decimal(v or "0") for v in values), Decimal("0.00")))
                    if not doc["serie"] or not doc["numero"] or (not rvie and not doc["contraparte"]):
                        doc["observaciones"].append("Identificador incompleto; requiere revisión.")
                    if doc["numero_final"] and _numero(doc["numero_final"]) != _numero(doc["numero"]):
                        doc["observaciones"].append("Rango de comprobantes; no es una relación uno a uno.")
                    if moneda != "PEN":
                        doc["observaciones"].append("Moneda extranjera o no informada; verificar moneda contable y tipo de cambio.")
                    if not doc["fecha_emision"] or any(doc[k] is None for k in ("total", "base", "igv")):
                        doc["observaciones"].append("Datos de comparación incompletos.")
                    docs.append(doc)
                    if len(docs) > MAX_FILAS:
                        raise ValueError("La propuesta supera 20.000 comprobantes.")
                except (ValueError, UnicodeError, InvalidOperation) as exc:
                    raise ValueError(f"TXT SIRE, línea {i}: {exc}") from exc
    if not docs:
        # No inferir ausencia de operaciones solo por un archivo sin filas.
        raise ValueError("El archivo no contiene comprobantes; verifica la propuesta directamente en SUNAT.")
    return docs


def _numero(n):
    n = str(n or "").strip().upper()
    return (n.lstrip("0") or "0") if n.isdigit() else n


def _clave(doc, libro):
    tipo, serie, numero = doc["tipo"], doc["serie"].strip().upper(), _numero(doc["numero"])
    # En RCE el emisor forma parte de la identidad; no confundir proveedores.
    if not tipo or not serie or not numero or (libro == "rce" and not doc["contraparte"]):
        return None
    return (tipo, serie, numero, doc["contraparte"].strip() if libro == "rce" else "")


def _local(comprobante):
    return {
        "id": comprobante.id, "tipo": comprobante.tipo_comprobante, "serie": comprobante.serie,
        "numero": comprobante.numero, "tipo_documento": comprobante.tipo_documento_contraparte or "",
        "contraparte": comprobante.numero_documento_contraparte,
        "razon_social": comprobante.razon_social_contraparte,
        "fecha_emision": comprobante.fecha_emision.isoformat(),
        "moneda": comprobante.codigo_moneda, "total": str(comprobante.importe_total),
        "base": str(comprobante.base_gravada), "igv": str(comprobante.igv),
        "estado": comprobante.estado, "periodo_tributario": comprobante.periodo_tributario,
        "datos_sire": getattr(comprobante, "datos_sire", None),
        "fecha_vencimiento": comprobante.fecha_vencimiento.isoformat() if comprobante.fecha_vencimiento else None,
        "tipo_cambio": str(comprobante.tipo_cambio) if comprobante.tipo_cambio is not None else None,
        "base_exonerada": str(comprobante.base_exonerada), "base_inafecta": str(comprobante.base_inafecta),
        "isc": str(comprobante.isc), "otros_tributos": str(comprobante.otros_tributos),
        "otros_cargos": str(comprobante.otros_cargos),
        "tipo_comprobante_modificado": comprobante.tipo_comprobante_modificado,
        "serie_modificada": comprobante.serie_modificada, "numero_modificado": comprobante.numero_modificado,
        "fecha_emision_modificada": comprobante.fecha_emision_modificada.isoformat() if comprobante.fecha_emision_modificada else None,
    }


def comparar(propuesta, locales, libro, periodo):
    sunat, local = defaultdict(list), defaultdict(list)
    for idx, doc in enumerate(propuesta):
        sunat[_clave(doc, libro) or ("incompleto_sunat", idx)].append(doc)
    for doc in locales:
        key = _clave(doc, libro) or ("incompleto_local", doc["id"])
        # La asignación explícita prevalece sobre la fecha de emisión. Una
        # coincidencia asignada a otro período se muestra para revisión.
        asignado = doc.get("periodo_tributario")
        if key in sunat or asignado == periodo or (
                asignado is None and doc["fecha_emision"][:7].replace("-", "") == periodo):
            local[key].append(doc)
    filas = []
    for key in dict.fromkeys([*sunat, *local]):
        s, l = sunat.get(key, []), local.get(key, [])
        motivos = []
        if len(s) > 1 or len(l) > 1 or len(key) != 4:
            estado = "REVISAR"
            motivos.append("Identificador incompleto o repetido; no se vincula automáticamente.")
        elif l and l[0].get("periodo_tributario") not in (None, periodo):
            estado = "REVISAR"
            motivos.append("El comprobante local está asignado a otro período tributario.")
        elif s and s[0]["observaciones"]:
            estado = "REVISAR"
            motivos.extend(s[0]["observaciones"])
        elif not s:
            estado = "SOLO_LOCAL"
            motivos.append("Asignado al período; no figura en la propuesta." if l[0].get("periodo_tributario") else "Emitido en el mes, sin período asignado; no figura en la propuesta.")
        elif not l:
            estado = "SOLO_SUNAT"
            motivos.append("No encontrado en los comprobantes locales de este libro.")
        else:
            a, b = s[0], l[0]
            if a["moneda"] != b["moneda"]:
                motivos.append("Moneda distinta.")
            for field, label in (("fecha_emision", "Fecha de emisión"), ("contraparte", "Documento de contraparte"),
                                 ("tipo_documento", "Tipo de documento de contraparte")):
                if a[field] != b[field]:
                    motivos.append(f"{label} distinto.")
            if a["moneda"] == b["moneda"] == "PEN":
                for field, label in (("base", "Base gravada"), ("igv", "IGV"), ("total", "Importe total")):
                    if Decimal(a[field]) != Decimal(b[field]):
                        motivos.append(f"{label} distinto.")
            estado = "DIFERENTE" if motivos else "COINCIDE"
        filas.append({"estado": estado, "sunat": s, "local": l, "motivos": motivos})
    counts = Counter(f["estado"] for f in filas)
    return {"filas": filas, "conteos": {e: counts[e] for e in ESTADOS},
            "total_sunat": len(propuesta), "total_local": sum(len(f["local"]) for f in filas),
            "criterio_local": "Período tributario explícito. Los comprobantes sin asignación se muestran por emisión o identidad solo para revisión; no son candidatos confirmados de carga."}


class SireConciliacionService(SunatApiService):
    """Exporta propuestas y registros con tickets separados, sin modificar libros."""

    def solicitar(self, empresa_id, libro, periodo):
        empresa = self._obtener_empresa_activa(empresa_id)
        validar_periodo(periodo)
        token = self.oauth.obtener_token(empresa_id, "sire").access_token
        endpoint = "exportapropuesta" if libro == "rvie" else "exportacioncomprobantepropuesta"
        params = {"codTipoArchivo": "0"}
        if libro == "rce":
            params["codOrigenEnvio"] = "2"
        try:
            try:
                result = self._request_json(empresa_id, "sire", "GET",
                    f"{BASE}/{libro}/propuesta/web/propuesta/{periodo}/{endpoint}", token, params=params)
            except SunatApiError as error:
                # El manual vigente RVIE v31 (5.18) indica exportapropuesta.
                # v29 documentaba exportarpropuesta. Solo probar la variante ante un 404 real,
                # nunca ante errores de permiso, validación o servidor.
                if libro != "rvie" or error.upstream_status != 404:
                    raise
                result = self._request_json(empresa_id, "sire", "GET",
                    f"{BASE}/rvie/propuesta/web/propuesta/{periodo}/exportarpropuesta", token, params=params)
        except SunatApiError as exc:
            # Solo los códigos documentados para ausencia de registros, sin otros
            # errores de validación, permiten comparar una propuesta vacía.
            if exc.status_code == 400 and exc.error_codes and set(exc.error_codes) <= (
                {"1070"} if libro == "rvie" else {"1070", "1518"}
            ):
                return {"ticket": None, "estado": "SUNAT informó que no existen documentos",
                        "listo": True, "comparacion": self._comparar_docs(empresa, libro, periodo, [])}
            raise
        return self._ticket_solicitado(result)

    @staticmethod
    def _ticket_solicitado(result):
        try:
            ticket = validar_ticket(str(result["numTicket"]))
        except (KeyError, TypeError, ValueError) as exc:
            raise SunatApiError("SUNAT no devolvió un ticket de descarga reconocible.") from exc
        return {"ticket": ticket, "estado": "Solicitado", "listo": False}

    def consultar(self, empresa_id, libro, periodo, ticket, incluir_original=False):
        empresa = self._obtener_empresa_activa(empresa_id)
        estado, archivos = self._consultar_archivos(empresa_id, libro, periodo, ticket, "10")
        if archivos is None:
            return estado
        resultado = dict(estado, comparacion=self._comparar(empresa, libro, periodo, archivos))
        if incluir_original:
            resultado.update(self._originales(archivos))
        return resultado

    @staticmethod
    def _originales(archivos):
        # Conservar una única descarga tal cual. Si SUNAT devuelve partes, crear
        # una envoltura local sin modificar el contenido original de cada parte.
        if len(archivos) == 1:
            contenido = archivos[0]
        else:
            buffer = BytesIO()
            with ZipFile(buffer, "w") as z:
                for i, archivo in enumerate(archivos, 1):
                    extension = "zip" if is_zipfile(BytesIO(archivo)) else "txt"
                    z.writestr(f"parte_{i:03d}.{extension}", archivo)
            contenido = buffer.getvalue()
        return {"archivo_b64": b64encode(contenido).decode("ascii"),
                "partes": len(archivos), "extension": "zip" if is_zipfile(BytesIO(contenido)) else "txt"}

    def solicitar_registro_rvie(self, empresa_id, periodo):
        # Manual RVIE v29, 5.27: descarga del libro por período (proceso 23).
        self._obtener_empresa_activa(empresa_id)
        validar_periodo(periodo)
        token = self.oauth.obtener_token(empresa_id, "sire").access_token
        result = self._request_json(empresa_id, "sire", "GET",
            f"{BASE}/rvierce/gestionlibro/web/registroslibros/descarga", token,
            params={"perTributario": periodo, "codOrigenEnvio": "2",
                    "codTipoArchivo": "0", "codProceso": "23", "codLibro": LIBROS["rvie"]})
        return self._ticket_solicitado(result)

    def solicitar_registro_rce(self, empresa_id, periodo, moneda="PEN"):
        # Manual RCE 5.51: la evidencia y el anexo I identifican el
        # proceso 70 como descarga RCE. Origen 2 = servicio web.
        self._obtener_empresa_activa(empresa_id)
        validar_periodo(periodo)
        if moneda not in ("PEN", "USD"):
            raise ValueError("Selecciona PEN o USD para la consulta del registro RCE.")
        token = self.oauth.obtener_token(empresa_id, "sire").access_token
        result = self._request_json(empresa_id, "sire", "GET",
            f"{BASE}/rce/ajustesposteriores/web/ajustesposteriores/{periodo}/solicitardescarga",
            token, params={"codTipoArchivo": "0", "codMoneda": moneda,
                           "codProceso": "70", "codOrigen": "2", "lisPeriodos": periodo})
        return self._ticket_solicitado(result)

    def consultar_registro_rvie(self, empresa_id, periodo, ticket):
        return self._consultar_registro(empresa_id, "rvie", periodo, ticket, "23")

    def consultar_registro_rce(self, empresa_id, periodo, ticket):
        return self._consultar_registro(empresa_id, "rce", periodo, ticket, "70")

    def _consultar_registro(self, empresa_id, libro, periodo, ticket, proceso):
        empresa = self._obtener_empresa_activa(empresa_id)
        estado, archivos = self._consultar_archivos(empresa_id, libro, periodo, ticket, proceso)
        if archivos is None:
            return estado
        # No interpretar el formato de libro presentado como propuesta.
        return dict(estado, **self._originales(archivos), empresa_id=empresa_id,
                    periodo=periodo, libro=libro, ruc=empresa.ruc)

    def _consultar_archivos(self, empresa_id, libro, periodo, ticket, proceso):
        validar_periodo(periodo)
        validar_ticket(ticket)
        token = self.oauth.obtener_token(empresa_id, "sire").access_token
        result = self._request_json(empresa_id, "sire", "GET", f"{MASIVO}/consultaestadotickets",
            token, params={"perIni": periodo, "perFin": periodo, "page": 1, "perPage": 20,
            "numTicket": ticket, "codLibro": LIBROS[libro], "codOrigenEnvio": "2"})
        if not isinstance(result, dict) or not isinstance(result.get("registros"), list):
            raise SunatApiError("La respuesta de estado del ticket no tiene el formato esperado.")
        matches = [r for r in result["registros"] if isinstance(r, dict)
                   and str(r.get("numTicket")) == ticket and str(r.get("perTributario")) == periodo
                   and (r.get("codLibro") is None or str(r["codLibro"]) == LIBROS[libro])]
        if not matches:
            return {"ticket": ticket, "estado": "Todavía no disponible para este período", "listo": False}, None
        if len(matches) != 1 or str(matches[0].get("codProceso")) != proceso:
            raise SunatApiError("El ticket no corresponde al tipo de descarga solicitado para este período.", 400)
        record = matches[0]
        codigo = str(record.get("codEstadoProceso") or "").zfill(2)
        estado = str(record.get("desEstadoProceso") or codigo or "Sin estado")
        if codigo != "06":
            return {"ticket": ticket, "estado": estado, "codigo": codigo, "listo": False}, None
        reportes = record.get("archivoReporte")
        if not isinstance(reportes, list) or not reportes or len(reportes) > 100:
            raise SunatApiError("El ticket terminó pero no contiene archivos de reporte reconocibles.")
        archivos, nombres, total = [], set(), 0
        for reporte in reportes:
            if not isinstance(reporte, dict):
                raise SunatApiError("Metadatos del archivo de SUNAT no reconocidos.")
            nombre = reporte.get("nomArchivoReporte")
            if not isinstance(nombre, str) or not nombre or nombre in nombres:
                raise SunatApiError("SUNAT devolvió archivos de reporte duplicados o sin nombre.")
            nombres.add(nombre)
            tipo = reporte.get("codTipoArchivoReporte", reporte.get("codTipoAchivoReporte"))
            params = {"nomArchivoReporte": nombre, "codTipoArchivoReporte": "null" if tipo is None else str(tipo),
                      "codLibro": LIBROS[libro], "perTributario": periodo,
                      "codProceso": proceso, "numTicket": ticket}
            contenido = self._request_binary(empresa_id, f"{MASIVO}/archivoreporte", token,
                                              params, MAX_ARCHIVO - total)
            archivos.append(contenido)
            total += len(contenido)
        return {"ticket": ticket, "estado": estado, "listo": True}, archivos

    def _request_binary(self, empresa_id, url, token, params, limite):
        validar_consulta_sire("GET", url)
        if limite <= 0:
            raise ValueError("La descarga supera 20 MB.")
        for intento in range(2):
            if intento:
                token = self.oauth.obtener_token(empresa_id, "sire", force_refresh=True).access_token
            try:
                with requests.get(url, params=params, headers={
                    "Authorization": f"Bearer {token}", "Accept": "application/octet-stream, application/zip, application/json",
                }, stream=True, timeout=(5, 30), allow_redirects=False) as response:
                    if response.status_code == 401 and intento == 0:
                        continue
                    if response.status_code != 200:
                        raise SunatApiError(f"SUNAT no pudo entregar el archivo (HTTP {response.status_code}).")
                    data = bytearray()
                    for chunk in response.iter_content(chunk_size=65536):
                        if len(data) + len(chunk) > limite:
                            raise ValueError("El archivo de SUNAT supera el límite de 20 MB.")
                        data.extend(chunk)
                    if not is_zipfile(BytesIO(data)):
                        raise SunatApiError("SUNAT no devolvió un ZIP válido para el ticket.")
                    return bytes(data)
            except requests.RequestException as exc:
                raise SunatApiError("No se pudo descargar el archivo de SUNAT. Consulta nuevamente el ticket.") from exc
        raise SunatApiError("SUNAT no autorizó la descarga.", 401)

    def comparar_archivo(self, empresa_id, libro, periodo, contenido):
        empresa = self._obtener_empresa_activa(empresa_id)
        return self._comparar(empresa, libro, periodo, [contenido])

    def _comparar(self, empresa, libro, periodo, archivos):
        docs = leer_propuesta(archivos, libro, periodo, empresa.ruc)
        return self._comparar_docs(empresa, libro, periodo, docs)

    def _comparar_docs(self, empresa, libro, periodo, docs):
        operacion = "VENTA" if libro == "rvie" else "COMPRA"
        statement = select(Comprobante).where(Comprobante.empresa_id == empresa.id,
                  Comprobante.tipo_operacion == operacion).order_by(Comprobante.id).limit(MAX_LOCAL + 1)
        locales = []
        for c in self.db.scalars(statement):
            if len(locales) >= MAX_LOCAL:
                raise ValueError("Demasiados comprobantes locales para comparar sin truncar; reduce el volumen.")
            locales.append(_local(c))
        result = comparar(docs, locales, libro, periodo)
        if len(result["filas"]) > MAX_FILAS * 2:
            raise ValueError("El resultado excede el límite de comparación.")
        result.update({"empresa_id": empresa.id, "ruc": empresa.ruc, "libro": libro, "periodo": periodo})
        return result
