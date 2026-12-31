"""Cartera: cobros, pagos y reversos append-only; no modifica tablas existentes."""
from alembic import op
import sqlalchemy as sa

revision = "e4a9c71b2d60"
down_revision = "d2e5a71c9b40"
branch_labels = None
depends_on = None


def upgrade():
    if "movimientos_cartera" not in sa.inspect(op.get_bind()).get_table_names():
        op.create_table(
            "movimientos_cartera",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("asiento_origen_id", sa.Integer(), sa.ForeignKey("asientos_contables.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("reversion_de_id", sa.Integer(), sa.ForeignKey("movimientos_cartera.id", ondelete="RESTRICT")),
            sa.Column("solicitud", sa.String(36), nullable=False),
            sa.Column("fecha", sa.Date(), nullable=False),
            sa.Column("importe", sa.Numeric(14, 2), nullable=False),
            sa.Column("cuenta_efectivo", sa.String(12), nullable=False),
            sa.Column("nombre_efectivo", sa.String(200), nullable=False),
            sa.Column("cuenta_comercial", sa.String(12), nullable=False),
            sa.Column("nombre_comercial", sa.String(200), nullable=False),
            sa.Column("referencia", sa.String(120), nullable=False),
            sa.Column("fecha_creacion", sa.DateTime(), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
            sa.UniqueConstraint("asiento_origen_id", "solicitud", name="uq_cartera_solicitud"),
            sa.UniqueConstraint("reversion_de_id", name="uq_cartera_reversion"),
            sa.CheckConstraint("importe > 0", name="chk_cartera_importe"),
            mysql_engine="InnoDB", mysql_charset="utf8mb4", mysql_collate="utf8mb4_unicode_ci",
        )
    indices = {i["name"] for i in sa.inspect(op.get_bind()).get_indexes("movimientos_cartera")}
    if "ix_cartera_origen_fecha" not in indices:
        op.create_index("ix_cartera_origen_fecha", "movimientos_cartera", ["asiento_origen_id", "fecha"])


def downgrade():
    if op.get_bind().execute(sa.text("SELECT COUNT(*) FROM movimientos_cartera")).scalar():
        raise RuntimeError("No se puede revertir: existen movimientos de cartera registrados.")
    op.drop_table("movimientos_cartera")
