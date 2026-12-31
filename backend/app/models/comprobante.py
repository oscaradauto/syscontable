from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    Numeric,
    String,
    UniqueConstraint,
    text,
    event,
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.models.base import Base
from backend.app.core.identidad_comprobante import clave_datos, huella_clave


class Comprobante(Base):
    """Comprobante de compra o venta registrado para control contable y SIRE."""

    __tablename__ = "comprobantes"

    __table_args__ = (
        CheckConstraint(
            "tipo_operacion IN ('VENTA', 'COMPRA')",
            name="chk_comprobantes_tipo_operacion",
        ),
        CheckConstraint(
            "origen IN ('MANUAL', 'EXCEL', 'CSV', 'XML', 'SIRE')",
            name="chk_comprobantes_origen",
        ),
        CheckConstraint(
            "estado IN ('REGISTRADO', 'VALIDADO', 'OBSERVADO', 'CONCILIADO')",
            name="chk_comprobantes_estado",
        ),
        CheckConstraint(
            "("
            "tipo_comprobante_modificado IS NULL "
            "AND serie_modificada IS NULL "
            "AND numero_modificado IS NULL "
            "AND fecha_emision_modificada IS NULL"
            ") OR ("
            "tipo_comprobante_modificado IS NOT NULL "
            "AND serie_modificada IS NOT NULL "
            "AND numero_modificado IS NOT NULL "
            "AND fecha_emision_modificada IS NOT NULL"
            ")",
            name="chk_comprobantes_referencia_completa",
        ),
        UniqueConstraint(
            "empresa_id",
            "identidad",
            name="uq_comprobantes_identidad_empresa",
        ),
        Index(
            "ix_comprobantes_empresa_fecha",
            "empresa_id",
            "fecha_emision",
        ),
        Index(
            "ix_comprobantes_empresa_operacion_fecha",
            "empresa_id",
            "tipo_operacion",
            "fecha_emision",
        ),
        Index("ix_comprobantes_empresa_operacion_periodo", "empresa_id", "tipo_operacion", "periodo_tributario"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4",
         "mysql_collate": "utf8mb4_unicode_ci"},
    )

    id: Mapped[int] = mapped_column(
        Integer, primary_key=True, autoincrement=True
    )
    empresa_id: Mapped[int] = mapped_column(
        ForeignKey("empresas.id", ondelete="CASCADE"),
        nullable=False,
    )

    tipo_operacion: Mapped[str] = mapped_column(String(10), nullable=False)
    tipo_comprobante: Mapped[str] = mapped_column(String(2), nullable=False)
    serie: Mapped[str] = mapped_column(String(20), nullable=False)
    numero: Mapped[str] = mapped_column(String(20), nullable=False)

    identidad: Mapped[str] = mapped_column(String(64), nullable=False)
    fuente_sire: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)

    # Documento original al que hace referencia una nota de crédito o débito.
    tipo_comprobante_modificado: Mapped[str | None] = mapped_column(
        String(2), nullable=True
    )
    serie_modificada: Mapped[str | None] = mapped_column(
        String(20), nullable=True
    )
    numero_modificado: Mapped[str | None] = mapped_column(
        String(20), nullable=True
    )
    fecha_emision_modificada: Mapped[date | None] = mapped_column(
        Date, nullable=True
    )

    tipo_documento_contraparte: Mapped[str | None] = mapped_column(
        String(2), nullable=True
    )
    numero_documento_contraparte: Mapped[str] = mapped_column(
        String(15), nullable=False
    )
    razon_social_contraparte: Mapped[str] = mapped_column(
        String(200), nullable=False
    )

    # NULL = pendiente de asignación explícita (no inferir del mes de emisión).
    periodo_tributario: Mapped[str | None] = mapped_column(String(6), nullable=True)
    datos_sire: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    fecha_emision: Mapped[date] = mapped_column(Date, nullable=False)
    fecha_vencimiento: Mapped[date | None] = mapped_column(
        Date, nullable=True
    )
    codigo_moneda: Mapped[str] = mapped_column(
        String(3), nullable=False, default="PEN",
        server_default=text("'PEN'"),
    )
    tipo_cambio: Mapped[Decimal | None] = mapped_column(
        Numeric(14, 6), nullable=True
    )

    # Los importes admiten signo negativo para notas de crédito y ajustes SIRE.
    base_gravada: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, default=Decimal("0.00"),
        server_default=text("0.00"),
    )
    base_exonerada: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, default=Decimal("0.00"),
        server_default=text("0.00"),
    )
    base_inafecta: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, default=Decimal("0.00"),
        server_default=text("0.00"),
    )
    igv: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, default=Decimal("0.00"),
        server_default=text("0.00"),
    )
    isc: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, default=Decimal("0.00"),
        server_default=text("0.00"),
    )
    otros_tributos: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, default=Decimal("0.00"),
        server_default=text("0.00"),
    )
    otros_cargos: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, default=Decimal("0.00"),
        server_default=text("0.00"),
    )
    importe_total: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False
    )

    origen: Mapped[str] = mapped_column(
        String(10), nullable=False, default="MANUAL",
        server_default=text("'MANUAL'"),
    )
    archivo_origen: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )
    estado: Mapped[str] = mapped_column(
        String(15), nullable=False, default="REGISTRADO",
        server_default=text("'REGISTRADO'"),
    )

    fecha_creacion: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=text("CURRENT_TIMESTAMP")
    )
    fecha_actualizacion: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=text(
            "CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP"
        ),
    )


@event.listens_for(Comprobante, "before_insert")
@event.listens_for(Comprobante, "before_update")
def _asignar_identidad(mapper, connection, target):
    target.identidad = huella_clave(clave_datos(target))
