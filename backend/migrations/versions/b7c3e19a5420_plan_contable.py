"""Plan contable multiempresa y clasificación de comprobantes, sin cambiar las tablas existentes."""
from alembic import op
import sqlalchemy as sa

revision = "b7c3e19a5420"
down_revision = "a6c2e9b4d710"
branch_labels = None
depends_on = None


def upgrade():
    options = dict(mysql_engine="InnoDB", mysql_charset="utf8mb4", mysql_collate="utf8mb4_unicode_ci")
    op.create_table(
        "cuentas_contables",
        sa.Column("empresa_id", sa.Integer(), sa.ForeignKey("empresas.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("codigo", sa.String(12), primary_key=True),
        sa.Column("nombre", sa.String(200), nullable=False),
        sa.Column("imputable", sa.Boolean(), nullable=False),
        sa.Column("activa", sa.Boolean(), nullable=False),
        **options,
    )
    op.create_table(
        "clasificaciones_contables",
        sa.Column("empresa_id", sa.Integer(), primary_key=True),
        sa.Column("libro", sa.String(4), primary_key=True),
        sa.Column("periodo", sa.String(6), primary_key=True),
        sa.Column("tipo", sa.String(2), primary_key=True),
        sa.Column("serie", sa.String(20), primary_key=True),
        sa.Column("numero", sa.String(20), primary_key=True),
        sa.Column("tipo_documento", sa.String(2), primary_key=True),
        sa.Column("contraparte", sa.String(15), primary_key=True),
        sa.Column("cuenta_codigo", sa.String(12), nullable=False),
        sa.Column("fecha_actualizacion", sa.DateTime(), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.ForeignKeyConstraint(["empresa_id", "cuenta_codigo"], ["cuentas_contables.empresa_id", "cuentas_contables.codigo"],
                                name="fk_clasificacion_cuenta_empresa", ondelete="RESTRICT"),
        **options,
    )


def downgrade():
    for table in ("clasificaciones_contables", "cuentas_contables"):
        if op.get_bind().execute(sa.text(f"SELECT COUNT(*) FROM {table}")).scalar():
            raise RuntimeError("No se puede revertir: existen datos del plan contable.")
    op.drop_table("clasificaciones_contables")
    op.drop_table("cuentas_contables")
