"""Perfil tributario explícito y manifiesto de carga SIRE."""
from alembic import op
import sqlalchemy as sa

revision = "f3a8d216c740"
down_revision = "e1b7c492a830"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("comprobantes", sa.Column("datos_sire", sa.JSON(), nullable=True))
    op.add_column("sire_operaciones", sa.Column("correlativo", sa.Integer(), nullable=False, server_default="1"))
    op.add_column("sire_operaciones", sa.Column("archivo", sa.JSON(), nullable=True))
    op.add_column("sire_operaciones", sa.Column("errores_archivo", sa.JSON(), nullable=True))


def downgrade():
    conn = op.get_bind()
    if (conn.execute(sa.text("SELECT COUNT(*) FROM comprobantes WHERE datos_sire IS NOT NULL")).scalar()
        or conn.execute(sa.text("SELECT COUNT(*) FROM sire_operaciones WHERE accion <> 'ACEPTAR' OR archivo IS NOT NULL OR errores_archivo IS NOT NULL")).scalar()):
        raise RuntimeError("No se puede revertir: existen perfiles u operaciones de carga SIRE.")
    op.drop_column("sire_operaciones", "errores_archivo")
    op.drop_column("sire_operaciones", "archivo")
    op.drop_column("sire_operaciones", "correlativo")
    op.drop_column("comprobantes", "datos_sire")
