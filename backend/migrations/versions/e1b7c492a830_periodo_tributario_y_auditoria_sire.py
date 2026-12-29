"""Período tributario explícito y auditoría persistente SIRE.

Revision ID: e1b7c492a830
Revises: d8f3b6a21c90
"""
from alembic import op
import sqlalchemy as sa

revision = "e1b7c492a830"
down_revision = "d8f3b6a21c90"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("comprobantes", sa.Column("periodo_tributario", sa.String(6), nullable=True))
    op.create_index("ix_comprobantes_empresa_operacion_periodo", "comprobantes",
                    ["empresa_id", "tipo_operacion", "periodo_tributario"])
    op.create_table("sire_operaciones",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("empresa_id", sa.Integer(), sa.ForeignKey("empresas.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("ruc", sa.String(11), nullable=False),
        sa.Column("libro", sa.String(4), nullable=False),
        sa.Column("periodo", sa.String(6), nullable=False),
        sa.Column("accion", sa.String(15), nullable=False),
        sa.Column("estado", sa.String(30), nullable=False),
        sa.Column("clave_envio", sa.String(100)),
        sa.Column("ticket_revision", sa.String(20)),
        sa.Column("ticket_operacion", sa.String(20)),
        sa.Column("huella", sa.String(64)),
        sa.Column("cantidad", sa.Integer()),
        sa.Column("codigo_sunat", sa.String(10)),
        sa.Column("fecha_creacion", sa.DateTime(), nullable=False),
        sa.Column("fecha_revision", sa.DateTime()),
        sa.Column("fecha_envio", sa.DateTime()),
        sa.Column("fecha_actualizacion", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("clave_envio", name="uq_sire_operacion_envio"),
        mysql_engine="InnoDB", mysql_charset="utf8mb4")
    op.create_index("ix_sire_operacion_periodo", "sire_operaciones", ["empresa_id", "libro", "periodo"])
    op.create_table("sire_eventos",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("operacion_id", sa.String(36), sa.ForeignKey("sire_operaciones.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("estado", sa.String(30), nullable=False),
        sa.Column("codigo_sunat", sa.String(10)),
        sa.Column("fecha_utc", sa.DateTime(), nullable=False),
        mysql_engine="InnoDB", mysql_charset="utf8mb4")
    op.create_index("ix_sire_evento_operacion", "sire_eventos", ["operacion_id", "id"])


def downgrade():
    # No revertir si existe auditoría o períodos asignados: se perderían datos.
    conn = op.get_bind()
    if (conn.execute(sa.text("SELECT COUNT(*) FROM sire_operaciones")).scalar()
            or conn.execute(sa.text("SELECT COUNT(*) FROM comprobantes WHERE periodo_tributario IS NOT NULL")).scalar()):
        raise RuntimeError("No se puede revertir: existen operaciones SIRE o períodos tributarios asignados.")
    op.drop_table("sire_eventos")
    op.drop_table("sire_operaciones")
    op.drop_index("ix_comprobantes_empresa_operacion_periodo", table_name="comprobantes")
    op.drop_column("comprobantes", "periodo_tributario")
