"""Preparación y registro transaccional de asientos en MySQL; sin conexión SUNAT."""
from datetime import date
import calendar
from backend.app.core.cartera import registro_diario
from backend.app.core.informes_contables import orden_asiento
from backend.app.services.cartera_service import movimientos_empresa
from decimal import Decimal, InvalidOperation
import re

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from backend.app.core.diario import identidad_local, huella_json, propuesta_ordinaria
from backend.app.models.comprobante import Comprobante
from backend.app.models.cuenta_contable import CuentaContable, ClasificacionContable
from backend.app.models.empresa import Empresa
from backend.app.models.libro_diario import AsientoContable, LineaAsiento

MAX_DOCUMENTOS = 20_000


class DiarioConflictError(ValueError):
    pass


class LibroDiarioService:
    def __init__(self, db):
        self.db = db

    def _empresa(self, empresa_id, escribir=False):
        q = select(Empresa).where(Empresa.id == empresa_id)
        e = self.db.scalar(q.with_for_update() if escribir else q)
        if e is None:
            raise LookupError("Empresa no encontrada.")
        if escribir and not e.activo:
            raise ValueError("Empresa inactiva.")
        return e

    @staticmethod
    def _periodo(periodo):
        if not re.fullmatch(r"[1-9][0-9]{3}(0[1-9]|1[0-2])", periodo):
            raise ValueError("Período tributario no válido.")

    def _analizar(self, empresa_id, periodo, datos, seleccion=None):
        self._periodo(periodo)
        confirmar = seleccion is not None
        e = self._empresa(empresa_id, escribir=confirmar)
        if not e.activo:
            raise ValueError("Empresa inactiva.")
        if datos.fecha_contable is not None and datos.fecha_contable.strftime("%Y%m") != periodo:
            raise ValueError("La fecha contable debe pertenecer al período.")
        operacion = "VENTA" if datos.libro == "rvie" else "COMPRA"
        q = select(Comprobante).where(Comprobante.empresa_id == empresa_id,
            Comprobante.periodo_tributario == periodo, Comprobante.tipo_operacion == operacion)
        if confirmar:
            q = q.where(Comprobante.id.in_(seleccion)).with_for_update()
        docs = list(self.db.scalars(q.order_by(Comprobante.id).limit(MAX_DOCUMENTOS+1)))
        if len(docs) > MAX_DOCUMENTOS:
            raise ValueError("El período supera el límite de preparación de asientos.")
        catalogo = {c.codigo: c for c in self.db.scalars(select(CuentaContable).where(CuentaContable.empresa_id == empresa_id))}
        contra = catalogo.get(datos.cuenta_contrapartida)
        if not contra or not contra.activa or not contra.imputable or not contra.codigo.startswith(("12", "13") if operacion == "VENTA" else ("42", "43")):
            raise ValueError("La cuenta de contrapartida no es una cuenta comercial válida de la empresa.")
        tax = catalogo.get(datos.cuenta_igv)
        if datos.cuenta_igv is not None and (not tax or not tax.activa or not tax.imputable or not tax.codigo.startswith("4011")):
            raise ValueError("La cuenta de IGV no es una cuenta activa e imputable de la empresa.")
        clasif_rows = self.db.scalars(select(ClasificacionContable).where(
            ClasificacionContable.empresa_id == empresa_id, ClasificacionContable.libro == datos.libro,
            ClasificacionContable.periodo == periodo))
        clasif = {(c.tipo,c.serie,c.numero,c.tipo_documento,c.contraparte): c.cuenta_codigo for c in clasif_rows}
        existentes = dict(self.db.execute(select(AsientoContable.comprobante_id, AsientoContable.id).where(
            AsientoContable.empresa_id == empresa_id, AsientoContable.periodo == periodo,
            AsientoContable.tipo_operacion == operacion)).all())
        filas = []
        for c in docs:
            fila = {
                "comprobante_id": c.id, "tipo": c.tipo_comprobante, "serie": c.serie, "numero": c.numero,
                "contraparte": c.numero_documento_contraparte, "razon_social": c.razon_social_contraparte,
                "fecha_emision": c.fecha_emision.isoformat(), "total": str(c.importe_total), "moneda": c.codigo_moneda,
                "cuenta_principal": "", "estado": "REVISAR", "detalle": "",
                "asiento_id": existentes.get(c.id), "huella": None, "propuesta": None,
            }
            if c.id in existentes:
                fila.update(estado="REGISTRADO", detalle=f"Asiento local #{existentes[c.id]}.")
            else:
                try:
                    key = identidad_local(datos.libro, c)
                    codigo = clasif.get(key)
                    fila["cuenta_principal"] = codigo or ""
                    fecha = datos.fecha_contable or c.fecha_emision
                    p = propuesta_ordinaria(c, catalogo.get(codigo), contra, tax, fecha, periodo, datos.libro)
                    p["documento"]["empresa_ruc"] = e.ruc
                    # La huella vincula empresa/RUC, documento, fecha, importes y cuentas exactas.
                    h = huella_json({"empresa_id": empresa_id, "ruc": e.ruc, "propuesta": p})
                    fila.update(estado="LISTO", detalle="Cuadrado; requiere confirmación contable.", huella=h, propuesta=p)
                except (ValueError, InvalidOperation) as exc:
                    fila["detalle"] = str(exc) if isinstance(exc, ValueError) else "Importe no reconocido."
            filas.append(fila)
        return e, filas

    def preparar(self, empresa_id, periodo, datos):
        e, filas = self._analizar(empresa_id, periodo, datos)
        return {"empresa_id": empresa_id, "ruc": e.ruc, "periodo": periodo, "libro": datos.libro,
                "filas": filas, "listos": sum(f["estado"] == "LISTO" for f in filas)}

    def confirmar(self, empresa_id, periodo, datos):
        seleccion = {d.comprobante_id: d.huella for d in datos.seleccion}
        try:
            e, filas = self._analizar(empresa_id, periodo, datos, seleccion)
            if len(filas) != len(seleccion) or any(
                f["estado"] != "LISTO" or f["huella"] != seleccion.get(f["comprobante_id"]) for f in filas):
                raise DiarioConflictError("Cambió la propuesta o ya existe un asiento. No se guardó ningún asiento; vuelve a previsualizar.")
            nuevos = []
            for f in filas:
                p = f["propuesta"]
                a = AsientoContable(
                    empresa_id=empresa_id, comprobante_id=f["comprobante_id"], periodo=periodo,
                    fecha_contable=date.fromisoformat(p["fecha_contable"]), tipo_operacion=p["tipo_operacion"],
                    glosa=p["glosa"], total=Decimal(p["total"]), documento=p["documento"],
                    identidad_clasificacion=p["identidad_clasificacion"], huella=f["huella"],
                )
                a.lineas = [LineaAsiento(**{**l, "debe": Decimal(l["debe"]), "haber": Decimal(l["haber"])}) for l in p["lineas"]]
                self.db.add(a)
                nuevos.append(a)
            self.db.flush()
            ids = [a.id for a in nuevos]
            self.db.commit()
            return {"registrados": len(ids), "asientos": ids}
        except IntegrityError as exc:
            self.db.rollback()
            raise DiarioConflictError("Conflicto al registrar asientos. No se guardó ninguno; vuelve a previsualizar.") from exc
        except Exception:
            self.db.rollback()
            raise

    def listar(self, empresa_id, periodo):
        self._periodo(periodo)
        e = self._empresa(empresa_id)
        q = select(AsientoContable).where(AsientoContable.empresa_id == empresa_id, AsientoContable.periodo == periodo)
        rows = list(self.db.scalars(q.options(selectinload(AsientoContable.lineas)).order_by(
            AsientoContable.fecha_contable, AsientoContable.id).limit(MAX_DOCUMENTOS+1)))
        if len(rows) > MAX_DOCUMENTOS:
            raise ValueError("El período supera el límite de consulta.")
        debe = Decimal(0)
        haber = Decimal(0)
        asientos = []
        for a in rows:
            lineas = [{"orden": l.orden, "cuenta_codigo": l.cuenta_codigo, "cuenta_nombre": l.cuenta_nombre,
                       "concepto": l.concepto, "debe": str(l.debe), "haber": str(l.haber)} for l in a.lineas]
            d = sum((Decimal(l["debe"]) for l in lineas), Decimal(0))
            h = sum((Decimal(l["haber"]) for l in lineas), Decimal(0))
            debe += d
            haber += h
            asientos.append({"id": a.id, "comprobante_id": a.comprobante_id, "fecha_contable": a.fecha_contable.isoformat(),
                            "tipo_operacion": a.tipo_operacion, "glosa": a.glosa, "documento": a.documento,
                            "lineas": lineas, "total_debe": str(d), "total_haber": str(h),
                            "cuadrado": d == h == a.total and d > 0, "fecha_creacion": a.fecha_creacion.isoformat()})
        y,m = int(periodo[:4]),int(periodo[4:])
        movimientos = movimientos_empresa(self.db, empresa_id, date(y,m,calendar.monthrange(y,m)[1]),
                                           desde=date(y,m,1), limite=MAX_DOCUMENTOS-len(asientos))
        for movimiento in movimientos:
            a = registro_diario(movimiento)
            importe = Decimal(a["total"])
            debe += importe
            haber += importe
            asientos.append(dict(a,total_debe=str(importe),total_haber=str(importe),cuadrado=True))
        asientos.sort(key=lambda a: (a["fecha_contable"], orden_asiento(a["id"])))
        return {"empresa_id": empresa_id, "ruc": e.ruc, "periodo": periodo, "asientos": asientos,
                "total_debe": str(debe), "total_haber": str(haber)}
