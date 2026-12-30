"""Libro Diario local: nuevas tablas sin modificar comprobantes existentes."""
from alembic import op
import sqlalchemy as sa

revision = "d2e5a71c9b40"
down_revision = "c9d4a21e8b60"
branch_labels = None
depends_on = None


def upgrade():
    options = dict(mysql_engine="InnoDB", mysql_charset="utf8mb4", mysql_collate="utf8mb4_unicode_ci")
    tables = set(sa.inspect(op.get_bind()).get_table_names())
    if "asientos_contables" not in tables:
        op.create_table(
            "asientos_contables",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("empresa_id", sa.Integer(), sa.ForeignKey("empresas.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("comprobante_id", sa.Integer(), sa.ForeignKey("comprobantes.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("periodo", sa.String(6), nullable=False),
            sa.Column("fecha_contable", sa.Date(), nullable=False),
            sa.Column("tipo_operacion", sa.String(10), nullable=False),
            sa.Column("glosa", sa.String(255), nullable=False),
            sa.Column("total", sa.Numeric(14, 2), nullable=False),
            sa.Column("identidad_clasificacion", sa.String(64), nullable=False),
            sa.Column("documento", sa.JSON(), nullable=False),
            sa.Column("huella", sa.String(64), nullable=False),
            sa.Column("fecha_creacion", sa.DateTime(), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
            sa.UniqueConstraint("comprobante_id", name="uq_asiento_comprobante"),
            sa.CheckConstraint("tipo_operacion IN ('COMPRA', 'VENTA')", name="chk_asiento_operacion"),
            sa.CheckConstraint("total > 0", name="chk_asiento_total_positivo"),
            **options,
        )
    indices = {i["name"] for i in sa.inspect(op.get_bind()).get_indexes("asientos_contables")}
    if "ix_asiento_empresa_periodo_fecha" not in indices:
        op.create_index("ix_asiento_empresa_periodo_fecha", "asientos_contables", ["empresa_id", "periodo", "fecha_contable"])
    if "ix_asiento_clasificacion" not in indices:
        op.create_index("ix_asiento_clasificacion", "asientos_contables",
                        ["empresa_id", "periodo", "tipo_operacion", "identidad_clasificacion"])
    if "lineas_asientos_contables" not in tables:
        op.create_table(
            "lineas_asientos_contables",
            sa.Column("asiento_id", sa.Integer(), sa.ForeignKey("asientos_contables.id", ondelete="RESTRICT"), primary_key=True),
            sa.Column("orden", sa.Integer(), primary_key=True),
            sa.Column("cuenta_codigo", sa.String(12), nullable=False),
            sa.Column("cuenta_nombre", sa.String(200), nullable=False),
            sa.Column("concepto", sa.String(60), nullable=False),
            sa.Column("debe", sa.Numeric(14, 2), nullable=False),
            sa.Column("haber", sa.Numeric(14, 2), nullable=False),
            sa.CheckConstraint("(debe > 0 AND haber = 0) OR (haber > 0 AND debe = 0)", name="chk_linea_asiento_lado"),
            **options,
        )


def downgrade():
    if op.get_bind().execute(sa.text("SELECT COUNT(*) FROM asientos_contables")).scalar():
        raise RuntimeError("No se puede revertir: existen asientos contables registrados.")
    op.drop_table("lineas_asientos_contables")
    op.drop_table("asientos_contables")
