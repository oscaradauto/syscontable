import csv
import io
import re
import unicodedata
import zipfile
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.utils.datetime import from_excel
from pydantic import ValidationError
from sqlalchemy import select, tuple_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.models.comprobante import Comprobante
from backend.app.models.empresa import Empresa
from backend.app.schemas.comprobante import ComprobanteCreate


MAX_FILE_SIZE = 10 * 1024 * 1024
MAX_ROWS = 5000

CAMPOS_REQUERIDOS = {
    "tipo_operacion",
    "tipo_comprobante",
    "serie",
    "numero",
    "numero_documento_contraparte",
    "razon_social_contraparte",
    "fecha_emision",
    "importe_total",
}

CAMPOS_TEXTO = {
    "tipo_operacion", "tipo_comprobante", "serie", "numero",
    "tipo_comprobante_modificado", "serie_modificada", "numero_modificado",
    "tipo_documento_contraparte", "numero_documento_contraparte",
    "razon_social_contraparte", "codigo_moneda", "periodo_tributario",
}

ALIAS_COLUMNAS = {
    "tipo operacion": "tipo_operacion",
    "tipo de operacion": "tipo_operacion",
    "operacion": "tipo_operacion",
    "tipo comprobante": "tipo_comprobante",
    "tipo de comprobante": "tipo_comprobante",
    "codigo tipo comprobante": "tipo_comprobante",
    "serie comprobante": "serie",
    "serie": "serie",
    "numero comprobante": "numero",
    "nro comprobante": "numero",
    "numero": "numero",
    "nro": "numero",
    "tipo documento contraparte": "tipo_documento_contraparte",
    "tipo doc contraparte": "tipo_documento_contraparte",
    "tipo documento": "tipo_documento_contraparte",
    "numero documento contraparte": "numero_documento_contraparte",
    "numero documento": "numero_documento_contraparte",
    "ruc dni": "numero_documento_contraparte",
    "ruc proveedor": "numero_documento_contraparte",
    "ruc cliente": "numero_documento_contraparte",
    "razon social contraparte": "razon_social_contraparte",
    "razon social": "razon_social_contraparte",
    "cliente proveedor": "razon_social_contraparte",
    "periodo tributario": "periodo_tributario",
    "periodo": "periodo_tributario",
    "fecha emision": "fecha_emision",
    "fecha de emision": "fecha_emision",
    "fecha vencimiento": "fecha_vencimiento",
    "fecha de vencimiento": "fecha_vencimiento",
    "codigo moneda": "codigo_moneda",
    "moneda": "codigo_moneda",
    "tipo cambio": "tipo_cambio",
    "base gravada": "base_gravada",
    "base exonerada": "base_exonerada",
    "base inafecta": "base_inafecta",
    "igv": "igv",
    "isc": "isc",
    "otros tributos": "otros_tributos",
    "otros cargos": "otros_cargos",
    "importe total": "importe_total",
    "total": "importe_total",
    "tipo comprobante modificado": "tipo_comprobante_modificado",
    "tipo documento modificado": "tipo_comprobante_modificado",
    "serie modificada": "serie_modificada",
    "serie comprobante modificado": "serie_modificada",
    "numero modificado": "numero_modificado",
    "numero comprobante modificado": "numero_modificado",
    "fecha emision modificada": "fecha_emision_modificada",
    "fecha comprobante modificado": "fecha_emision_modificada",
}

CAMPOS_DECIMALES = {
    "tipo_cambio", "base_gravada", "base_exonerada", "base_inafecta",
    "igv", "isc", "otros_tributos", "otros_cargos", "importe_total",
}
CAMPOS_FECHA = {
    "fecha_emision", "fecha_vencimiento", "fecha_emision_modificada"
}


class ImportFileError(ValueError):
    """El archivo de importación no cumple el formato o los límites permitidos."""


class ImportConflictError(ImportFileError):
    """La base de datos cambió entre la revisión y la confirmación."""


class ComprobanteImportService:
    """Valida archivos, detecta duplicados y confirma importaciones de forma atómica."""

    def __init__(self, db: Session):
        self.db = db

    @staticmethod
    def _normalizar_encabezado(value) -> str:
        texto = unicodedata.normalize("NFKD", str(value or ""))
        texto = "".join(c for c in texto if not unicodedata.combining(c))
        texto = re.sub(r"[^a-zA-Z0-9]+", " ", texto.lower())
        return " ".join(texto.split())

    @staticmethod
    def _valor_texto(value):
        if value is None or str(value).strip() == "":
            return None
        if isinstance(value, float) and value.is_integer():
            return str(int(value))
        if isinstance(value, Decimal) and value == value.to_integral_value():
            return str(value.quantize(Decimal("1")))
        return str(value).strip()

    @staticmethod
    def _decimal(value, campo):
        if value is None or str(value).strip() == "":
            if campo == "tipo_cambio":
                return None
            return Decimal("0.00") if campo != "importe_total" else None
        if isinstance(value, bool):
            raise ValueError(f"{campo}: ingresa un importe numérico.")
        try:
            texto = str(value).strip().replace(" ", "")
            if "," in texto and "." in texto:
                if texto.rfind(",") > texto.rfind("."):
                    texto = texto.replace(".", "").replace(",", ".")
                else:
                    texto = texto.replace(",", "")
            elif "," in texto:
                texto = texto.replace(",", ".")
            resultado = Decimal(texto)
            if not resultado.is_finite():
                raise InvalidOperation
            return resultado
        except (InvalidOperation, ValueError):
            raise ValueError(f"{campo}: ingresa un importe numérico válido.") from None

    @staticmethod
    def _fecha(value, campo):
        if value is None or str(value).strip() == "":
            if campo == "fecha_emision":
                raise ValueError("La fecha de emisión es obligatoria.")
            return None
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            try:
                convertido = from_excel(value)
                return convertido.date() if isinstance(convertido, datetime) else convertido
            except Exception:
                pass
        texto = str(value).strip()
        for formato in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d"):
            try:
                return datetime.strptime(texto, formato).date()
            except ValueError:
                continue
        raise ValueError(
            f"{campo}: usa una fecha válida (DD/MM/AAAA o AAAA-MM-DD)."
        )

    def _leer_csv(self, contenido: bytes):
        texto = None
        for encoding in ("utf-8-sig", "cp1252", "latin-1"):
            try:
                texto = contenido.decode(encoding)
                break
            except UnicodeDecodeError:
                continue
        if texto is None or "\x00" in texto:
            raise ImportFileError("El archivo CSV no tiene una codificación de texto válida.")

        muestra = texto[:8192]
        try:
            dialecto = csv.Sniffer().sniff(muestra, delimiters=",;\t|")
        except csv.Error:
            dialecto = csv.excel
        filas = []
        for fila in csv.reader(io.StringIO(texto), dialecto):
            filas.append(fila)
            if len(filas) > MAX_ROWS + 1:
                raise ImportFileError(
                    f"El archivo supera el máximo de {MAX_ROWS} comprobantes por importación."
                )
        return filas

    def _leer_excel(self, contenido: bytes):
        if not zipfile.is_zipfile(io.BytesIO(contenido)):
            raise ImportFileError("El archivo XLSX no es válido o está dañado.")
        try:
            libro = load_workbook(
                io.BytesIO(contenido), read_only=True, data_only=True
            )
        except Exception as error:
            raise ImportFileError("No se pudo leer el archivo Excel.") from error
        try:
            hoja = libro.active
            filas = []
            for fila in hoja.iter_rows(values_only=True):
                filas.append(fila)
                if len(filas) > MAX_ROWS + 1:
                    raise ImportFileError(
                        f"El archivo supera el máximo de {MAX_ROWS} comprobantes por importación."
                    )
            return filas
        finally:
            libro.close()

    def _leer_filas(self, contenido: bytes, filename: str):
        extension = Path(filename or "").suffix.lower()
        if extension not in {".csv", ".xlsx"}:
            raise ImportFileError("Formato no permitido. Adjunta un archivo .xlsx o .csv.")
        if not contenido:
            raise ImportFileError("El archivo está vacío.")
        if len(contenido) > MAX_FILE_SIZE:
            raise ImportFileError("El archivo supera el límite de 10 MB.")
        filas = (
            self._leer_excel(contenido)
            if extension == ".xlsx"
            else self._leer_csv(contenido)
        )
        if not filas:
            raise ImportFileError("El archivo no contiene encabezados ni registros.")

        encabezados_originales = list(filas[0])
        columnas = []
        for indice, encabezado in enumerate(encabezados_originales):
            normalizado = self._normalizar_encabezado(encabezado)
            campo = ALIAS_COLUMNAS.get(normalizado)
            if campo is None and normalizado in ComprobanteCreate.model_fields:
                campo = normalizado
            if campo:
                if campo in columnas:
                    raise ImportFileError(
                        f"El encabezado para '{campo}' aparece más de una vez."
                    )
                columnas.append(campo)
            else:
                columnas.append(None)

        faltantes = CAMPOS_REQUERIDOS - {campo for campo in columnas if campo}
        if faltantes:
            nombres = ", ".join(sorted(faltantes))
            raise ImportFileError(f"Faltan columnas obligatorias: {nombres}.")

        registros = []
        for numero_fila, valores in enumerate(filas[1:], start=2):
            if not any(valor is not None and str(valor).strip() for valor in valores):
                continue
            if len(registros) >= MAX_ROWS:
                raise ImportFileError(
                    f"El archivo supera el máximo de {MAX_ROWS} comprobantes por importación."
                )
            fila = {}
            for indice, campo in enumerate(columnas):
                if campo and indice < len(valores):
                    fila[campo] = valores[indice]
            registros.append((numero_fila, fila))

        if not registros:
            raise ImportFileError("El archivo no contiene comprobantes para procesar.")
        return registros, extension[1:].upper()

    def _validar_fila(self, fila, origen, filename):
        datos = {}
        for campo, valor in fila.items():
            if campo in CAMPOS_TEXTO:
                texto = self._valor_texto(valor)
                if campo == "codigo_moneda" and texto is None:
                    texto = "PEN"
                if campo in {"tipo_comprobante", "tipo_comprobante_modificado"} and texto and texto.isdigit():
                    texto = texto.zfill(2)
                datos[campo] = texto.upper() if campo in {
                    "tipo_operacion", "tipo_comprobante", "serie",
                    "tipo_comprobante_modificado", "serie_modificada",
                    "codigo_moneda",
                } and texto is not None else texto
            elif campo in CAMPOS_DECIMALES:
                datos[campo] = self._decimal(valor, campo)
            elif campo in CAMPOS_FECHA:
                datos[campo] = self._fecha(valor, campo)
            else:
                datos[campo] = valor

        datos["origen"] = origen
        datos["archivo_origen"] = Path(filename).name[:255]
        return ComprobanteCreate.model_validate(datos)

    @staticmethod
    def _clave(datos):
        return (
            datos.tipo_operacion,
            datos.tipo_comprobante,
            datos.serie.strip().upper(),
            datos.numero.strip().upper(),
        )

    def _claves_existentes(self, empresa_id, claves):
        existentes = set()
        claves = list(claves)
        for inicio in range(0, len(claves), 400):
            bloque = claves[inicio:inicio + 400]
            statement = select(
                Comprobante.tipo_operacion,
                Comprobante.tipo_comprobante,
                Comprobante.serie,
                Comprobante.numero,
            ).where(
                Comprobante.empresa_id == empresa_id,
                tuple_(
                    Comprobante.tipo_operacion,
                    Comprobante.tipo_comprobante,
                    Comprobante.serie,
                    Comprobante.numero,
                ).in_(bloque),
            )
            for fila in self.db.execute(statement).all():
                tipo_operacion, tipo_comprobante, serie, numero = tuple(fila)
                existentes.add((
                    tipo_operacion,
                    tipo_comprobante,
                    str(serie).strip().upper(),
                    str(numero).strip().upper(),
                ))
        return existentes

    def previsualizar(self, empresa_id, contenido, filename):
        empresa = self.db.get(Empresa, empresa_id)
        if empresa is None:
            raise LookupError("No se encontró la empresa solicitada.")
        if not empresa.activo:
            raise ValueError("No se pueden importar comprobantes en una empresa inactiva.")

        filas, formato = self._leer_filas(contenido, filename)
        origen = "EXCEL" if formato == "XLSX" else "CSV"
        resultados = []
        claves_candidatas = set()

        for numero_fila, fila in filas:
            try:
                comprobante = self._validar_fila(fila, origen, filename)
                clave = self._clave(comprobante)
                claves_candidatas.add(clave)
                resultados.append({
                    "fila": numero_fila,
                    "estado": "PENDIENTE",
                    "errores": [],
                    "datos": comprobante.model_dump(mode="json"),
                    "_clave": clave,
                })
            except (ValidationError, ValueError, TypeError) as error:
                if isinstance(error, ValidationError):
                    errores = [
                        f"{'.'.join(str(p) for p in item['loc'])}: {item['msg']}"
                        for item in error.errors()
                    ]
                else:
                    errores = [str(error)]
                resultados.append({
                    "fila": numero_fila,
                    "estado": "ERROR",
                    "errores": errores,
                    "datos": None,
                    "_clave": None,
                })

        existentes = self._claves_existentes(empresa_id, claves_candidatas)
        vistos_archivo = set()
        for resultado in resultados:
            clave = resultado["_clave"]
            if clave is None:
                continue
            if clave in existentes:
                resultado["estado"] = "DUPLICADO_BD"
                resultado["errores"] = [
                    "Ya existe un comprobante con el mismo tipo, serie y número en esta empresa."
                ]
            elif clave in vistos_archivo:
                resultado["estado"] = "DUPLICADO_ARCHIVO"
                resultado["errores"] = [
                    "El comprobante está repetido dentro del archivo."
                ]
            else:
                resultado["estado"] = "VALIDO"
                vistos_archivo.add(clave)
            resultado.pop("_clave", None)

        total = len(resultados)
        validos = sum(item["estado"] == "VALIDO" for item in resultados)
        return {
            "archivo": Path(filename).name,
            "formato": formato,
            "seleccion_filas_disponible": True,
            "total_filas": total,
            "validos": validos,
            "errores": sum(item["estado"] == "ERROR" for item in resultados),
            "duplicados_bd": sum(item["estado"] == "DUPLICADO_BD" for item in resultados),
            "duplicados_archivo": sum(
                item["estado"] == "DUPLICADO_ARCHIVO" for item in resultados
            ),
            "filas": resultados,
        }

    def confirmar(self, empresa_id, contenido, filename, filas_autorizadas=None):
        vista = self.previsualizar(empresa_id, contenido, filename)
        filas_validas = [
            fila for fila in vista["filas"] if fila["estado"] == "VALIDO"
        ]
        if filas_autorizadas is not None:
            if (
                not isinstance(filas_autorizadas, list)
                or not filas_autorizadas
                or len(filas_autorizadas) > MAX_ROWS
                or any(type(numero) is not int or numero < 2 for numero in filas_autorizadas)
                or len(set(filas_autorizadas)) != len(filas_autorizadas)
            ):
                raise ImportFileError("Selecciona filas válidas y sin repeticiones para importar.")
            autorizadas = set(filas_autorizadas)
            disponibles = {fila["fila"] for fila in filas_validas}
            if not autorizadas.issubset(disponibles):
                raise ImportConflictError(
                    "Las filas autorizadas ya no están disponibles para importar. "
                    "Vuelve a previsualizar el archivo."
                )
            filas_validas = [
                fila for fila in filas_validas if fila["fila"] in autorizadas
            ]
        if not filas_validas:
            vista["filas_importadas"] = []
            vista["importados"] = 0
            vista["mensaje"] = "No hay comprobantes válidos para importar."
            return vista

        try:
            for fila in filas_validas:
                datos = ComprobanteCreate.model_validate(fila["datos"])
                self.db.add(Comprobante(
                    empresa_id=empresa_id,
                    **datos.model_dump(),
                    estado="REGISTRADO",
                ))
            self.db.commit()
        except IntegrityError as error:
            self.db.rollback()
            raise ImportConflictError(
                "Los comprobantes cambiaron mientras se confirmaba la importación. "
                "Vuelve a previsualizar el archivo antes de intentarlo nuevamente."
            ) from error
        except Exception:
            self.db.rollback()
            raise

        vista["filas_importadas"] = [fila["fila"] for fila in filas_validas]
        vista["importados"] = len(filas_validas)
        vista["mensaje"] = "Importación completada."
        return vista
