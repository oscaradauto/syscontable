from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models.comprobante import Comprobante
from backend.app.models.libro_diario import AsientoContable


class ComprobanteRepository:
    """Acceso a datos de comprobantes, siempre acotado a una empresa."""

    def __init__(self, db: Session):
        self.db = db

    def get_by_id(self, empresa_id: int, comprobante_id: int, *, bloquear=False) -> Comprobante | None:
        statement = select(Comprobante).where(
            Comprobante.empresa_id == empresa_id,
            Comprobante.id == comprobante_id,
        )
        return self.db.scalar(statement.with_for_update() if bloquear else statement)

    def tiene_asiento(self, empresa_id: int, comprobante_id: int) -> bool:
        q = select(AsientoContable.id).where(
            AsientoContable.empresa_id == empresa_id,
            AsientoContable.comprobante_id == comprobante_id,
        ).with_for_update()
        return self.db.scalar(q) is not None

    def get_all(
        self,
        empresa_id: int,
        skip: int = 0,
        limit: int = 100,
        tipo_operacion: str | None = None,
        estado: str | None = None,
        fecha_desde: date | None = None,
        fecha_hasta: date | None = None,
    ) -> list[Comprobante]:
        statement = select(Comprobante).where(
            Comprobante.empresa_id == empresa_id
        )

        if tipo_operacion:
            statement = statement.where(
                Comprobante.tipo_operacion == tipo_operacion
            )
        if estado:
            statement = statement.where(Comprobante.estado == estado)
        if fecha_desde:
            statement = statement.where(Comprobante.fecha_emision >= fecha_desde)
        if fecha_hasta:
            statement = statement.where(Comprobante.fecha_emision <= fecha_hasta)

        statement = (
            statement.order_by(
                Comprobante.fecha_emision.desc(),
                Comprobante.id.desc(),
            )
            .offset(skip)
            .limit(limit)
        )
        return list(self.db.scalars(statement).all())

    def create(self, comprobante: Comprobante) -> Comprobante:
        self.db.add(comprobante)
        self.db.flush()
        self.db.refresh(comprobante)
        return comprobante

    def update(self, comprobante: Comprobante) -> Comprobante:
        self.db.flush()
        self.db.refresh(comprobante)
        return comprobante

    def delete(self, comprobante: Comprobante) -> None:
        self.db.delete(comprobante)
        self.db.flush()
