"""Crea la base de comprobantes de compras y ventas.

Revision ID: c4e7a91d2b60
Revises: 9a4c1e7b2d10
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c4e7a91d2b60"
down_revision: Union[str, Sequence[str], None] = "9a4c1e7b2d10"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "comprobantes",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("empresa_id", sa.Integer(), nullable=False),
        sa.Column("tipo_operacion", sa.String(length=10), nullable=False),
        sa.Column("tipo_comprobante", sa.String(length=2), nullable=False),
        sa.Column("serie", sa.String(length=20), nullable=False),
        sa.Column("numero", sa.String(length=20), nullable=False),
        sa.Column("tipo_documento_contraparte", sa.String(length=2), nullable=True),
        sa.Column("numero_documento_contraparte", sa.String(length=15), nullable=False),
        sa.Column("razon_social_contraparte", sa.String(length=200), nullable=False),
        sa.Column("fecha_emision", sa.Date(), nullable=False),
        sa.Column("fecha_vencimiento", sa.Date(), nullable=True),
        sa.Column("codigo_moneda", sa.String(length=3), server_default=sa.text("'PEN'"), nullable=False),
        sa.Column("tipo_cambio", sa.Numeric(precision=14, scale=6), nullable=True),
        sa.Column("base_gravada", sa.Numeric(precision=14, scale=2), server_default=sa.text("0.00"), nullable=False),
        sa.Column("base_exonerada", sa.Numeric(precision=14, scale=2), server_default=sa.text("0.00"), nullable=False),
        sa.Column("base_inafecta", sa.Numeric(precision=14, scale=2), server_default=sa.text("0.00"), nullable=False),
        sa.Column("igv", sa.Numeric(precision=14, scale=2), server_default=sa.text("0.00"), nullable=False),
        sa.Column("isc", sa.Numeric(precision=14, scale=2), server_default=sa.text("0.00"), nullable=False),
        sa.Column("otros_tributos", sa.Numeric(precision=14, scale=2), server_default=sa.text("0.00"), nullable=False),
        sa.Column("otros_cargos", sa.Numeric(precision=14, scale=2), server_default=sa.text("0.00"), nullable=False),
        sa.Column("importe_total", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("origen", sa.String(length=10), server_default=sa.text("'MANUAL'"), nullable=False),
        sa.Column("archivo_origen", sa.String(length=255), nullable=True),
        sa.Column("estado", sa.String(length=15), server_default=sa.text("'REGISTRADO'"), nullable=False),
        sa.Column("fecha_creacion", sa.DateTime(), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column(
            "fecha_actualizacion", sa.DateTime(),
            server_default=sa.text("CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "tipo_operacion IN ('VENTA', 'COMPRA')",
            name="chk_comprobantes_tipo_operacion",
        ),
        sa.CheckConstraint(
            "origen IN ('MANUAL', 'EXCEL', 'CSV', 'XML')",
            name="chk_comprobantes_origen",
        ),
        sa.CheckConstraint(
            "estado IN ('REGISTRADO', 'VALIDADO', 'OBSERVADO', 'CONCILIADO')",
            name="chk_comprobantes_estado",
        ),
        sa.CheckConstraint(
            "base_gravada >= 0 AND base_exonerada >= 0 "
            "AND base_inafecta >= 0 AND igv >= 0 AND isc >= 0 "
            "AND otros_tributos >= 0 AND otros_cargos >= 0 "
            "AND importe_total >= 0",
            name="chk_comprobantes_importes_no_negativos",
        ),
        sa.ForeignKeyConstraint(
            ["empresa_id"], ["empresas.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "empresa_id", "tipo_operacion", "tipo_comprobante",
            "serie", "numero",
            name="uq_comprobantes_documento_empresa",
        ),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
    )
    op.create_index(
        "ix_comprobantes_empresa_fecha",
        "comprobantes",
        ["empresa_id", "fecha_emision"],
    )
    op.create_index(
        "ix_comprobantes_empresa_operacion_fecha",
        "comprobantes",
        ["empresa_id", "tipo_operacion", "fecha_emision"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_comprobantes_empresa_operacion_fecha",
        table_name="comprobantes",
    )
    op.drop_index(
        "ix_comprobantes_empresa_fecha",
        table_name="comprobantes",
    )
    op.drop_table("comprobantes")
