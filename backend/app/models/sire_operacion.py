"""Bitácora persistente de preparación y ejecución de operaciones SIRE."""
from datetime import datetime
from sqlalchemy import DateTime, ForeignKey, Index, Integer, JSON, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from backend.app.models.base import Base


class SireOperacion(Base):
    __tablename__ = "sire_operaciones"
    __table_args__ = (
        UniqueConstraint("clave_envio", name="uq_sire_operacion_envio"),
        Index("ix_sire_operacion_periodo", "empresa_id", "libro", "periodo"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    empresa_id: Mapped[int] = mapped_column(ForeignKey("empresas.id", ondelete="RESTRICT"), nullable=False)
    ruc: Mapped[str] = mapped_column(String(11), nullable=False)
    libro: Mapped[str] = mapped_column(String(4), nullable=False)
    periodo: Mapped[str] = mapped_column(String(6), nullable=False)
    accion: Mapped[str] = mapped_column(String(15), nullable=False)
    estado: Mapped[str] = mapped_column(String(30), nullable=False)
    clave_envio: Mapped[str | None] = mapped_column(String(100), nullable=True)
    ticket_revision: Mapped[str | None] = mapped_column(String(20), nullable=True)
    ticket_operacion: Mapped[str | None] = mapped_column(String(20), nullable=True)
    huella: Mapped[str | None] = mapped_column(String(64), nullable=True)
    cantidad: Mapped[int | None] = mapped_column(Integer, nullable=True)
    correlativo: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default='1')
    archivo: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    errores_archivo: Mapped[list | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    codigo_sunat: Mapped[str | None] = mapped_column(String(10), nullable=True)
    fecha_creacion: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    fecha_revision: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    fecha_envio: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    fecha_actualizacion: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class SireEvento(Base):
    __tablename__ = "sire_eventos"
    __table_args__ = (Index("ix_sire_evento_operacion", "operacion_id", "id"),
                      {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"})
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    operacion_id: Mapped[str] = mapped_column(ForeignKey("sire_operaciones.id", ondelete="RESTRICT"), nullable=False)
    estado: Mapped[str] = mapped_column(String(30), nullable=False)
    codigo_sunat: Mapped[str | None] = mapped_column(String(10), nullable=True)
    fecha_utc: Mapped[datetime] = mapped_column(DateTime, nullable=False)
