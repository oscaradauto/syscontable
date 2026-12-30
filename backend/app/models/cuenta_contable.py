"""Plan por empresa y clasificación local de documentos (no asientos)."""
from datetime import datetime
from sqlalchemy import Boolean, DateTime, ForeignKey, ForeignKeyConstraint, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column
from backend.app.models.base import Base


class CuentaContable(Base):
    __tablename__ = "cuentas_contables"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"}

    empresa_id: Mapped[int] = mapped_column(ForeignKey("empresas.id", ondelete="CASCADE"), primary_key=True)
    codigo: Mapped[str] = mapped_column(String(12), primary_key=True)
    nombre: Mapped[str] = mapped_column(String(200), nullable=False)
    imputable: Mapped[bool] = mapped_column(Boolean, nullable=False)
    activa: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class ClasificacionContable(Base):
    __tablename__ = "clasificaciones_contables"
    __table_args__ = (
        ForeignKeyConstraint(["empresa_id", "cuenta_codigo"], ["cuentas_contables.empresa_id", "cuentas_contables.codigo"],
                             name="fk_clasificacion_cuenta_empresa", ondelete="RESTRICT"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )

    empresa_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    libro: Mapped[str] = mapped_column(String(4), primary_key=True)
    periodo: Mapped[str] = mapped_column(String(6), primary_key=True)
    tipo: Mapped[str] = mapped_column(String(2), primary_key=True)
    serie: Mapped[str] = mapped_column(String(20), primary_key=True)
    numero: Mapped[str] = mapped_column(String(20), primary_key=True)
    tipo_documento: Mapped[str] = mapped_column(String(2), primary_key=True)
    contraparte: Mapped[str] = mapped_column(String(15), primary_key=True)
    cuenta_codigo: Mapped[str] = mapped_column(String(12), nullable=False)
    fecha_actualizacion: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=text("CURRENT_TIMESTAMP"))
