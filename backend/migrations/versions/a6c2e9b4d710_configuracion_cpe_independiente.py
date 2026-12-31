"""Configuración OAuth independiente para consulta integrada de CPE."""
from alembic import op
import sqlalchemy as sa

revision = "a6c2e9b4d710"
down_revision = "f3a8d216c740"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "empresa_sunat_cpe_config",
        sa.Column("empresa_id", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("client_id", sa.String(36), nullable=False),
        sa.Column("client_secret_cifrado", sa.String(2000), nullable=False),
        sa.ForeignKeyConstraint(["empresa_id"], ["empresas.id"], ondelete="CASCADE"),
    )


def downgrade():
    if op.get_bind().execute(sa.text("SELECT COUNT(*) FROM empresa_sunat_cpe_config")).scalar():
        raise RuntimeError("No se puede revertir: existen configuraciones CPE.")
    op.drop_table("empresa_sunat_cpe_config")
