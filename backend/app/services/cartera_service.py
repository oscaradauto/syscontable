"""Control de cobros y pagos confirmados, solo sobre asientos ordinarios locales."""
from collections import defaultdict
from datetime import date
from decimal import Decimal
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from sqlalchemy.exc import IntegrityError

from backend.app.core.cartera import contrapartida, estado_cartera, registro_diario
from backend.app.models.cartera import MovimientoCartera
from backend.app.models.comprobante import Comprobante
from backend.app.models.cuenta_contable import CuentaContable
from backend.app.models.empresa import Empresa
from backend.app.models.libro_diario import AsientoContable

MAX_DOCUMENTOS = 20_000
MAX_MOVIMIENTOS = 50_000


class CarteraConflictError(ValueError):
    pass


def movimientos_empresa(db, empresa_id, hasta, desde=None, limite=MAX_MOVIMIENTOS):
    """Incluye solo movimientos de orígenes de la empresa; cargar relaciones en bloque."""
    q = (select(MovimientoCartera).join(MovimientoCartera.origen)
         .where(AsientoContable.empresa_id == empresa_id, MovimientoCartera.fecha <= hasta)
         .options(selectinload(MovimientoCartera.origen).selectinload(AsientoContable.lineas)))
    if desde is not None:
        q = q.where(MovimientoCartera.fecha >= desde)
    rows = list(db.scalars(q.order_by(MovimientoCartera.fecha, MovimientoCartera.id).limit(limite+1)))
    if len(rows) > limite:
        raise ValueError("El historial de movimientos excede el límite de consulta; no se muestran totales parciales.")
    return rows


class CarteraService:
    def __init__(self, db):
        self.db = db

    def _empresa(self, empresa_id, lock=False):
        q = select(Empresa).where(Empresa.id == empresa_id)
        e = self.db.scalar(q.with_for_update() if lock else q)
        if e is None:
            raise LookupError("Empresa no encontrada.")
        if not e.activo:
            raise ValueError("Empresa inactiva.")
        return e

    def _origen(self, empresa_id, asiento_id, lock=False):
        q = (select(AsientoContable, Comprobante.fecha_vencimiento)
             .join(Comprobante, (Comprobante.id == AsientoContable.comprobante_id) &
                   (Comprobante.empresa_id == AsientoContable.empresa_id))
             .where(AsientoContable.empresa_id == empresa_id, AsientoContable.id == asiento_id)
             .options(selectinload(AsientoContable.lineas)))
        row = self.db.execute(q.with_for_update() if lock else q).first()
        if row is None:
            raise LookupError("Comprobante contabilizado no encontrado en esta empresa.")
        return row

    def _historial(self, asiento_id, al, lock=False):
        q = (select(MovimientoCartera).where(MovimientoCartera.asiento_origen_id == asiento_id,
              MovimientoCartera.fecha <= al).order_by(MovimientoCartera.fecha, MovimientoCartera.id)
              .limit(MAX_MOVIMIENTOS+1))
        rows = list(self.db.scalars(q.with_for_update() if lock else q))
        if len(rows)>MAX_MOVIMIENTOS:
            raise ValueError("Historial de cartera demasiado extenso.")
        return rows

    @staticmethod
    def _fecha(al):
        if al > date.today():
            raise ValueError("No se admiten fechas futuras.")

    @staticmethod
    def _fila(a, vencimiento, ms, al):
        c = contrapartida(a)
        if any(m.fecha < a.fecha_contable or m.cuenta_comercial != c.cuenta_codigo or not
               m.cuenta_efectivo.startswith("10") for m in ms):
            raise ValueError("Historial de cartera no coincide con el asiento original.")
        neto, saldo, revertidos = estado_cartera(a.total, ms)
        d = a.documento
        # No inferir vencimiento si no está informado en el registro original.
        dias = (al-vencimiento).days if vencimiento and saldo>0 else 0
        estado = "LIQUIDADO" if saldo == 0 else "PARCIAL" if neto else "PENDIENTE"
        return dict(asiento_id=a.id, comprobante_id=a.comprobante_id, operacion=a.tipo_operacion,
                    tipo=d["tipo"], serie=d["serie"], numero=d["numero"], contraparte=d["contraparte"],
                    razon_social=d["razon_social"], fecha_emision=d["fecha_emision"],
                    fecha_contable=a.fecha_contable.isoformat(),
                    vencimiento=vencimiento.isoformat() if vencimiento else None,
                    vencido=dias>0, dias_vencido=max(0,dias), cuenta=c.cuenta_codigo,
                    total=str(a.total), liquidado=str(neto), saldo=str(saldo), estado=estado,
                    version=max((m.id for m in ms), default=0),
                    ultima_fecha=max((m.fecha for m in ms), default=a.fecha_contable).isoformat()), revertidos

    def listar(self, empresa_id, operacion, al):
        self._fecha(al)
        empresa = self._empresa(empresa_id)
        q = (select(AsientoContable, Comprobante.fecha_vencimiento)
             .join(Comprobante, (Comprobante.id == AsientoContable.comprobante_id) &
                   (Comprobante.empresa_id == AsientoContable.empresa_id))
             .where(AsientoContable.empresa_id == empresa_id, AsientoContable.tipo_operacion == operacion,
                    AsientoContable.fecha_contable <= al)
             .options(selectinload(AsientoContable.lineas))
             .order_by(AsientoContable.fecha_contable, AsientoContable.id).limit(MAX_DOCUMENTOS+1))
        docs = self.db.execute(q).all()
        if len(docs)>MAX_DOCUMENTOS:
            raise ValueError("Demasiados comprobantes; no se muestran saldos parciales.")
        ms = defaultdict(list)
        for m in movimientos_empresa(self.db, empresa_id, al):
            if m.origen.tipo_operacion == operacion:
                ms[m.asiento_origen_id].append(m)
        filas = [self._fila(a,v,ms[a.id],al)[0] for a,v in docs]
        cuentas = self.db.scalars(select(CuentaContable).where(CuentaContable.empresa_id == empresa_id,
            CuentaContable.activa.is_(True), CuentaContable.imputable.is_(True),
            CuentaContable.codigo.like("10%")).order_by(CuentaContable.codigo))
        return dict(empresa_id=empresa_id, ruc=empresa.ruc, operacion=operacion, al=al.isoformat(),
                    filas=filas, cuentas=[dict(codigo=c.codigo,nombre=c.nombre) for c in cuentas])

    def detalle(self, empresa_id, asiento_id, al):
        self._fecha(al)
        self._empresa(empresa_id)
        a,v = self._origen(empresa_id, asiento_id)
        if a.fecha_contable>al:
            raise LookupError("Comprobante aún no contabilizado a esta fecha.")
        ms = self._historial(a.id,al)
        fila, revertidos = self._fila(a,v,ms,al)
        return dict(empresa_id=empresa_id, al=al.isoformat(), fila=fila,
            movimientos=[dict(id=m.id, fecha=m.fecha.isoformat(), importe=str(m.importe),
                cuenta=m.cuenta_efectivo, nombre=m.nombre_efectivo, referencia=m.referencia,
                reverso_de=m.reversion_de_id, revertido=m.id in revertidos) for m in ms])

    def registrar(self, empresa_id, asiento_id, datos, reverso_id=None):
        """Serializa contra otros asientos, plan y cobros de la empresa. Sin llamadas SUNAT."""
        try:
            self._fecha(datos.fecha)
            self._empresa(empresa_id, lock=True)
            a,v = self._origen(empresa_id, asiento_id, lock=True)
            ms = self._historial(a.id,date.today(),lock=True)
            fila, revertidos = self._fila(a,v,ms,date.today())
            solicitud = str(datos.solicitud)
            existente = next((m for m in ms if m.solicitud == solicitud), None)
            if existente:
                coincide = existente.fecha == datos.fecha and existente.referencia == datos.referencia and existente.reversion_de_id == reverso_id
                if reverso_id is None:
                    coincide = coincide and existente.importe == datos.importe and existente.cuenta_efectivo == datos.cuenta_efectivo
                if not coincide:
                    raise CarteraConflictError("La solicitud ya fue utilizada para otros datos.")
                return dict(empresa_id=empresa_id, asiento_id=a.id, movimiento_id=existente.id, repetido=True)
            if datos.version != fila["version"]:
                raise CarteraConflictError("El saldo cambió. Actualiza la cartera antes de confirmar.")
            if datos.fecha < date.fromisoformat(fila["ultima_fecha"]):
                raise ValueError("La fecha no puede ser anterior al asiento original o al último movimiento.")
            c = contrapartida(a)
            if reverso_id is None:
                if datos.importe > Decimal(fila["saldo"]):
                    raise ValueError("El importe supera el saldo pendiente.")
                cuenta = self.db.get(CuentaContable,(empresa_id,datos.cuenta_efectivo))
                comercial = self.db.get(CuentaContable,(empresa_id,c.cuenta_codigo))
                if not cuenta or not cuenta.activa or not cuenta.imputable or not cuenta.codigo.startswith("10"):
                    raise ValueError("Selecciona una cuenta de efectivo activa e imputable (10) de la empresa.")
                if not comercial or not comercial.activa or not comercial.imputable:
                    raise ValueError("La cuenta comercial original debe estar activa e imputable.")
                if any(m.reversion_de_id is None and m.id not in revertidos and
                       m.referencia.casefold() == datos.referencia.casefold() and m.cuenta_efectivo == cuenta.codigo
                       and m.fecha == datos.fecha and m.importe == datos.importe for m in ms):
                    raise CarteraConflictError("Ya existe un movimiento igual para este comprobante.")
                valor, ec, en, cc, cn = datos.importe, cuenta.codigo, cuenta.nombre, c.cuenta_codigo, c.cuenta_nombre
            else:
                original = next((m for m in ms if m.id == reverso_id), None)
                if original is None:
                    raise LookupError("Movimiento no encontrado para este comprobante.")
                if original.reversion_de_id is not None or original.id in revertidos:
                    raise CarteraConflictError("Solo se puede revertir una vez un cobro o pago original.")
                valor, ec, en, cc, cn = (original.importe, original.cuenta_efectivo, original.nombre_efectivo,
                                         original.cuenta_comercial, original.nombre_comercial)
            mov = MovimientoCartera(asiento_origen_id=a.id, reversion_de_id=reverso_id, solicitud=solicitud,
                    fecha=datos.fecha, importe=valor, cuenta_efectivo=ec, nombre_efectivo=en,
                    cuenta_comercial=cc, nombre_comercial=cn, referencia=datos.referencia)
            self.db.add(mov)
            self.db.flush()
            result = dict(empresa_id=empresa_id, asiento_id=a.id, movimiento_id=mov.id, repetido=False)
            self.db.commit()
            return result
        except IntegrityError as exc:
            self.db.rollback()
            raise CarteraConflictError("Conflicto al registrar el movimiento. Actualiza la cartera.") from exc
        except Exception:
            self.db.rollback()
            raise
