"""Importación LOCAL de consultas SIRE: no usa credenciales ni API SUNAT."""
from collections import Counter
from datetime import datetime
from decimal import Decimal, InvalidOperation
import hashlib
import json
import re

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from backend.app.core.identidad_comprobante import clave_comprobante, huella_clave
from backend.app.core.sire_texto import _textos, MAX_FILAS
from backend.app.models.comprobante import Comprobante
from backend.app.models.empresa import Empresa
from backend.app.schemas.comprobante import ComprobanteCreate


ORIGENES = {"PROPUESTA NO PRESENTADA", "REGISTRO PRESENTADO"}


class SireImportConflict(ValueError):
    pass


def _fecha(v):
    if not v:
        return None
    for fmt in ("%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(v, fmt).date()
        except ValueError:
            pass
    raise ValueError("Fecha no reconocida.")


def _monto(v):
    if not v:
        return Decimal("0.00")
    if not re.fullmatch(r"[+-]?[0-9]{1,12}(?:\.[0-9]{1,2})?", v):
        raise ValueError("Importe no reconocido.")
    return Decimal(v)


def _identidad(c, libro):
    venta = libro == "rvie"
    return clave_comprobante("VENTA" if venta else "COMPRA", c[6], c[7],
                             c[8 if venta else 9], c[11 if venta else 12])


def _mapear(c, libro, periodo):
    """Solo casos cuyo significado puede representarse sin pérdida en compras/ventas."""
    venta = libro == "rvie"
    tipo, serie, numero = c[6], c[7], c[8 if venta else 9]
    final = c[9 if venta else 10]
    if tipo not in ("01", "03", "07", "08"):
        raise ValueError("Tipo de comprobante pendiente de clasificación manual.")
    if not re.fullmatch(r"[A-Z0-9]{1,20}", serie.upper()) or not re.fullmatch(r"[0-9]{1,20}", numero) or int(numero) == 0:
        raise ValueError("Serie o correlativo no reconocido.")
    if final and (not final.isdigit() or int(final) != int(numero)):
        raise ValueError("Rango de comprobantes: requiere revisión individual.")
    moneda = c[26 if venta else 25]
    if moneda != "PEN":
        raise ValueError("Documento en moneda extranjera: revisar importes y conversión antes de registrar.")
    if not venta and c[8]:
        raise ValueError("Año DAM informado: requiere revisión manual.")
    td, doc, nombre = c[10 if venta else 11:13 if venta else 14]
    td = td.lstrip("0") or "0"
    if td not in ("6", "1", "4", "7", "0") or not re.fullmatch(r"[A-Za-z0-9-]{1,15}", doc):
        raise ValueError("Identificación de contraparte incompleta o no reconocida.")
    if not venta and td != "6":
        raise ValueError("Proveedor sin RUC: requiere revisión manual.")
    if venta and tipo == "01" and td != "6":
        raise ValueError("Factura sin RUC del cliente: revisar documento.")
    if not nombre:
        raise ValueError("Razón social no informada.")
    if venta:
        if any(_monto(c[i]) != 0 for i in (13, 15, 17, 21, 22)):
            raise ValueError("Exportación, descuentos o IVAP requieren tratamiento contable específico.")
        base, igv, exo, ina, isc, icb, otro = [_monto(c[i]) for i in (14, 16, 18, 19, 20, 23, 24)]
        ref = c[28:32]
    else:
        if _monto(c[20]) != 0:
            raise ValueError("Adquisiciones no gravadas: no se puede distinguir exoneración de inafectación automáticamente.")
        base = sum((_monto(c[i]) for i in (14, 16, 18)), Decimal(0))
        igv = sum((_monto(c[i]) for i in (15, 17, 19)), Decimal(0))
        exo = ina = Decimal(0)
        isc, icb, otro = [_monto(c[i]) for i in (21, 22, 23)]
        if c[30]:
            raise ValueError("Referencia DAM: requiere revisión manual.")
        ref = c[27:30] + c[31:32]
    total_txt = c[25 if venta else 24]
    total = _monto(total_txt)
    if not total_txt or not total:
        raise ValueError("Total cero o no informado: revisar anulaciones y operaciones gratuitas.")
    partes = (base, igv, exo, ina, isc, icb, otro)
    if sum(partes) != total:
        raise ValueError("Los componentes no cuadran exactamente con el total.")
    if tipo == "07":
        if total >= 0 or any(v > 0 for v in partes):
            raise ValueError("Nota de crédito con signo no reconocido.")
    elif total <= 0 or any(v < 0 for v in partes):
        raise ValueError("Importes con signo no reconocido.")
    fecha = _fecha(c[4])
    if fecha is None:
        raise ValueError("Fecha de emisión no informada.")
    refs = {}
    if any(ref) or tipo in ("07", "08"):
        if len(ref) != 4 or not all(ref):
            raise ValueError("Referencia original incompleta.")
        refs = dict(fecha_emision_modificada=_fecha(ref[0]), tipo_comprobante_modificado=ref[1],
                    serie_modificada=ref[2], numero_modificado=ref[3])
        if refs["fecha_emision_modificada"] > fecha:
            raise ValueError("Referencia posterior a la emisión.")
    return ComprobanteCreate(
        tipo_operacion="VENTA" if venta else "COMPRA", tipo_comprobante=tipo, serie=serie,
        numero=numero, tipo_documento_contraparte=td, numero_documento_contraparte=doc,
        razon_social_contraparte=nombre, periodo_tributario=periodo,
        fecha_emision=fecha, fecha_vencimiento=_fecha(c[5]), codigo_moneda=moneda,
        base_gravada=base, igv=igv, base_exonerada=exo, base_inafecta=ina,
        isc=isc, otros_tributos=icb, otros_cargos=otro, importe_total=total, **refs,
    )


class SireImportacionService:
    def __init__(self, db):
        self.db = db

    def _analizar(self, empresa_id, libro, periodo, origen, ticket, contenido, soles):
        empresa = self.db.get(Empresa, empresa_id)
        if empresa is None:
            raise LookupError("No se encontró la empresa.")
        if not empresa.activo:
            raise ValueError("Empresa inactiva.")
        if libro not in ("rvie", "rce") or origen not in ORIGENES or not soles:
            raise ValueError("Confirma que los importes de la descarga están expresados en soles.")
        if not re.fullmatch(r"[0-9]{4}(0[1-9]|1[0-2])", periodo) or len(ticket) > 80:
            raise ValueError("Período o ticket no válido.")
        huella = hashlib.sha256(json.dumps([empresa_id, empresa.ruc, libro, periodo, origen, ticket],
                                           separators=(",", ":")).encode() + b"\0" + contenido).hexdigest()
        filas = []
        for archivo in _textos(contenido, "registro.txt"):
            for posicion, original in enumerate(archivo.filas, 1):
                c = [x.strip() for x in original]
                if posicion == 1 and len(c) >= 26 and "ruc" in c[0].lower() and "period" in c[2].lower().replace("í","i") and "car" in c[3].lower():
                    continue
                # Exigir el prefijo de los anexos y las referencias completas,
                # no interpretar otros tipos de reporte como comprobantes.
                if len(c) < (33 if libro == "rvie" else 32) or c[0] != empresa.ruc or c[2] != periodo:
                    raise ValueError("Formato, RUC o período del archivo no coincide con la consulta.")
                if not re.fullmatch(r"[0-9]{2}", c[6]):
                    raise ValueError("Formato de comprobante no reconocido.")
                clave = _identidad(c, libro)
                fila = {"fila": len(filas)+1, "tipo": c[6], "serie": c[7],
                        "numero": c[8 if libro == "rvie" else 9],
                        "contraparte": c[11 if libro == "rvie" else 12],
                        "fecha": c[4], "total": c[25 if libro == "rvie" else 24],
                        "estado": "NUEVO", "detalle": "", "_clave": clave,
                        "_datos": None, "_fuente": {"origen": origen, "ticket": ticket, "car": c[3],
                            "archivo": archivo.nombre, "fila_no_vacia": posicion, "campos": list(original),
                            "huella_paquete": huella}}
                try:
                    fila["_datos"] = _mapear(c, libro, periodo)
                except (ValueError, InvalidOperation, ValidationError) as exc:
                    fila.update(estado="REVISAR", detalle=(str(exc) if not isinstance(exc, ValidationError) else "Datos obligatorios o reglas de comprobante no satisfechos."))
                filas.append(fila)
        if not filas or len(filas) > MAX_FILAS:
            raise ValueError("No hay comprobantes o se excede el límite de filas.")
        conteos = Counter(f["_clave"] for f in filas)
        # Si hay rangos, no importar posibles documentos individuales superpuestos.
        grupos_rango = set()
        for f in filas:
            c = f["_fuente"]["campos"]
            final = c[9 if libro == "rvie" else 10].strip()
            n = f["numero"]
            if final and (not final.isdigit() or not n.isdigit() or int(final) != int(n)):
                k = f["_clave"]
                grupos_rango.add(k[:3] + k[4:])
        hashes = {huella_clave(f["_clave"]) for f in filas}
        existentes = {}
        hs = list(hashes)
        for i in range(0, len(hs), 400):
            for r in self.db.scalars(select(Comprobante).where(Comprobante.empresa_id == empresa_id,
                                                                Comprobante.identidad.in_(hs[i:i+400]))):
                existentes[r.identidad] = r
        campos = ("fecha_emision", "fecha_vencimiento", "tipo_documento_contraparte", "numero_documento_contraparte",
                  "codigo_moneda", "base_gravada", "base_exonerada", "base_inafecta", "igv", "isc", "otros_tributos",
                  "otros_cargos", "importe_total", "tipo_comprobante_modificado", "serie_modificada",
                  "numero_modificado", "fecha_emision_modificada")
        for f in filas:
            k = f["_clave"]
            if conteos[k] > 1 or k[:3]+k[4:] in grupos_rango:
                f.update(estado="REVISAR", detalle="Identidad repetida o posible superposición de rango en el archivo.")
                continue
            existente = existentes.get(huella_clave(k))
            if existente is None or f["estado"] != "NUEVO":
                continue
            if existente.periodo_tributario != periodo:
                f.update(estado="REVISAR", detalle="Ya existe en otro período o sin período asignado.")
            elif all(getattr(existente,c) == getattr(f["_datos"],c) for c in campos):
                f.update(estado="YA_REGISTRADO", detalle="Coincide con un comprobante local; no se modifica.", comprobante_id=existente.id)
            else:
                f.update(estado="REVISAR", detalle="Ya existe un comprobante local con diferencias; no se sobrescribe.")
        return huella, filas

    def previsualizar(self, *args):
        huella, filas = self._analizar(*args)
        return {"huella": huella, "filas": [{k:v for k,v in f.items() if not k.startswith("_")} for f in filas],
                "nuevos": sum(f["estado"] == "NUEVO" for f in filas)}

    def confirmar(self, empresa_id, libro, periodo, origen, ticket, contenido, soles, huella, seleccion):
        if (not isinstance(seleccion, list) or not seleccion or len(seleccion) > MAX_FILAS
                or any(type(i) is not int or i < 1 for i in seleccion) or len(set(seleccion)) != len(seleccion)):
            raise ValueError("Selecciona filas válidas sin repetición.")
        nueva_huella, filas = self._analizar(empresa_id, libro, periodo, origen, ticket, contenido, soles)
        if nueva_huella != huella:
            raise SireImportConflict("Cambió el archivo o el contexto; vuelve a previsualizar.")
        elegibles = {f["fila"]: f for f in filas if f["estado"] == "NUEVO"}
        if any(i not in elegibles for i in seleccion):
            raise SireImportConflict("Cambió la elegibilidad de una fila; no se guardó ninguna. Vuelve a previsualizar.")
        try:
            guardados = []
            for i in seleccion:
                f = elegibles[i]
                datos = f["_datos"].model_dump(exclude={"origen", "archivo_origen"})
                comprobante = Comprobante(empresa_id=empresa_id, **datos, origen="SIRE",
                                       archivo_origen=f["_fuente"]["archivo"], fuente_sire=f["_fuente"],
                                       estado="REGISTRADO")
                self.db.add(comprobante)
                guardados.append(comprobante)
            self.db.flush()
            ids = [c.id for c in guardados]
            self.db.commit()
        except IntegrityError as exc:
            self.db.rollback()
            raise SireImportConflict("Se detectó un conflicto de identidad. No se guardó ninguna fila.") from exc
        except Exception:
            self.db.rollback()
            raise
        return {"importados": len(seleccion), "comprobante_ids": ids}
