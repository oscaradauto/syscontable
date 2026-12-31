"""Asientos contables locales, inmutables y trazables al comprobante."""
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint, Date, DateTime, ForeignKey, Index, Integer, JSON,
    Numeric, String, UniqueConstraint, text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.app.models.base import Base


class AsientoContable(Base):
    __tablename__ = "asientos_contables"
    __table_args__ = (
        UniqueConstraint("comprobante_id", name="uq_asiento_comprobante"),
        CheckConstraint("tipo_operacion IN ('COMPRA', 'VENTA')", name="chk_asiento_operacion"),
        CheckConstraint("total > 0", name="chk_asiento_total_positivo"),
        Index("ix_asiento_empresa_periodo_fecha", "empresa_id", "periodo", "fecha_contable"),
        Index("ix_asiento_clasificacion", "empresa_id", "periodo", "tipo_operacion", "identidad_clasificacion"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    empresa_id: Mapped[int] = mapped_column(ForeignKey("empresas.id", ondelete="RESTRICT"), nullable=False)
    comprobante_id: Mapped[int] = mapped_column(ForeignKey("comprobantes.id", ondelete="RESTRICT"), nullable=False)
    periodo: Mapped[str] = mapped_column(String(6), nullable=False)
    fecha_contable: Mapped[date] = mapped_column(Date, nullable=False)
    tipo_operacion: Mapped[str] = mapped_column(String(10), nullable=False)
    glosa: Mapped[str] = mapped_column(String(255), nullable=False)
    total: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    identidad_clasificacion: Mapped[str] = mapped_column(String(64), nullable=False)
    documento: Mapped[dict] = mapped_column(JSON, nullable=False)
    huella: Mapped[str] = mapped_column(String(64), nullable=False)
    fecha_creacion: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=text("CURRENT_TIMESTAMP"))
    lineas: Mapped[list["LineaAsiento"]] = relationship(
        back_populates="asiento", order_by="LineaAsiento.orden", cascade="all, delete-orphan"
    )


class LineaAsiento(Base):
    __tablename__ = "lineas_asientos_contables"
    __table_args__ = (
        CheckConstraint("(debe > 0 AND haber = 0) OR (haber > 0 AND debe = 0)", name="chk_linea_asiento_lado"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )

    asiento_id: Mapped[int] = mapped_column(ForeignKey("asientos_contables.id", ondelete="RESTRICT"), primary_key=True)
    orden: Mapped[int] = mapped_column(Integer, primary_key=True)
    cuenta_codigo: Mapped[str] = mapped_column(String(12), nullable=False)
    cuenta_nombre: Mapped[str] = mapped_column(String(200), nullable=False)
    concepto: Mapped[str] = mapped_column(String(60), nullable=False)
    debe: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    haber: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    asiento: Mapped[AsientoContable] = relationship(back_populates="lineas")
