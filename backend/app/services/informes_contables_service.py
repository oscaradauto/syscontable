"""Consultas de solo lectura de empresa y Diario. No llama servicios SUNAT."""
import calendar
from datetime import date
from sqlalchemy import func, select
from backend.app.core.cartera import registro_diario
from backend.app.services.cartera_service import movimientos_empresa
from sqlalchemy.orm import selectinload

from backend.app.core.informes_contables import calcular_informes, validar_rango
from backend.app.models.comprobante import Comprobante
from backend.app.models.empresa import Empresa
from backend.app.models.libro_diario import AsientoContable

MAX_ASIENTOS = 30_000


class InformesContablesService:
    def __init__(self, db):
        self.db = db

    def consultar(self, empresa_id, desde, hasta):
        validar_rango(desde, hasta)
        empresa = self.db.scalar(select(Empresa).where(Empresa.id == empresa_id))
        if empresa is None:
            raise LookupError("Empresa no encontrada.")
        if not empresa.activo:
            raise ValueError("Empresa inactiva.")
        query = (select(AsientoContable)
                 .where(AsientoContable.empresa_id == empresa_id, AsientoContable.periodo <= hasta)
                 .options(selectinload(AsientoContable.lineas))
                 .order_by(AsientoContable.periodo, AsientoContable.fecha_contable, AsientoContable.id)
                 .limit(MAX_ASIENTOS + 1))
        asientos = list(self.db.scalars(query))
        if len(asientos) > MAX_ASIENTOS:
            raise ValueError("El historial supera el límite de 30.000 asientos para este informe. No se muestran totales parciales.")
        registros = [
            dict(id=a.id, periodo=a.periodo, fecha_contable=a.fecha_contable.isoformat(),
                 tipo_operacion=a.tipo_operacion, total=str(a.total), glosa=a.glosa, documento=a.documento,
                 lineas=[dict(orden=l.orden, cuenta_codigo=l.cuenta_codigo, cuenta_nombre=l.cuenta_nombre,
                              debe=str(l.debe), haber=str(l.haber)) for l in a.lineas])
            for a in asientos
        ]
        y,m = int(hasta[:4]),int(hasta[4:])
        movimientos = movimientos_empresa(self.db, empresa_id, date(y,m,calendar.monthrange(y,m)[1]),
                                          limite=MAX_ASIENTOS-len(asientos))
        registros.extend(registro_diario(m) for m in movimientos)
        r = calcular_informes(registros, desde, hasta)
        # Cobertura explícita: no confundir un Diario parcial con toda la contabilidad.
        tiene_asiento = select(AsientoContable.id).where(
            AsientoContable.empresa_id == empresa_id,
            AsientoContable.comprobante_id == Comprobante.id,
        ).exists()
        pendientes = dict(self.db.execute(
            select(Comprobante.tipo_operacion, func.count())
            .where(Comprobante.empresa_id == empresa_id, Comprobante.periodo_tributario.between(desde, hasta),
                   ~tiene_asiento)
            .group_by(Comprobante.tipo_operacion)).all())
        sin_periodo = self.db.scalar(select(func.count()).select_from(Comprobante)
            .where(Comprobante.empresa_id == empresa_id, Comprobante.periodo_tributario.is_(None)))
        return dict(r, empresa_id=empresa_id, ruc=empresa.ruc, desde=desde, hasta=hasta,
                    moneda="PEN", pendientes_ventas=pendientes.get("VENTA", 0),
                    pendientes_compras=pendientes.get("COMPRA", 0), sin_periodo=sin_periodo)
