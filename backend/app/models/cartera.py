"""Liquidaciones comerciales locales e inmutables, vinculadas al asiento original."""
from datetime import date, datetime
from decimal import Decimal
from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column, relationship
from backend.app.models.base import Base
from backend.app.models.libro_diario import AsientoContable


class MovimientoCartera(Base):
    __tablename__ = "movimientos_cartera"
    __table_args__ = (
        UniqueConstraint("asiento_origen_id", "solicitud", name="uq_cartera_solicitud"),
        UniqueConstraint("reversion_de_id", name="uq_cartera_reversion"),
        CheckConstraint("importe > 0", name="chk_cartera_importe"),
        Index("ix_cartera_origen_fecha", "asiento_origen_id", "fecha"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    asiento_origen_id: Mapped[int] = mapped_column(ForeignKey("asientos_contables.id", ondelete="RESTRICT"), nullable=False)
    reversion_de_id: Mapped[int | None] = mapped_column(ForeignKey("movimientos_cartera.id", ondelete="RESTRICT"))
    solicitud: Mapped[str] = mapped_column(String(36), nullable=False)
    fecha: Mapped[date] = mapped_column(Date, nullable=False)
    importe: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    cuenta_efectivo: Mapped[str] = mapped_column(String(12), nullable=False)
    nombre_efectivo: Mapped[str] = mapped_column(String(200), nullable=False)
    cuenta_comercial: Mapped[str] = mapped_column(String(12), nullable=False)
    nombre_comercial: Mapped[str] = mapped_column(String(200), nullable=False)
    referencia: Mapped[str] = mapped_column(String(120), nullable=False)
    fecha_creacion: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=text("CURRENT_TIMESTAMP"))
    origen: Mapped[AsientoContable] = relationship()
