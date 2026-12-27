
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# Identificadores de la migración
revision: str = "5fbfd6e9e5ea"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Crea la tabla empresas."""

    op.create_table(
        "empresas",

        sa.Column(
            "id",
            sa.Integer(),
            autoincrement=True,
            nullable=False
        ),

        sa.Column(
            "ruc",
            sa.String(11),
            nullable=False
        ),

        sa.Column(
            "razon_social",
            sa.String(200),
            nullable=False
        ),

        sa.Column(
            "nombre_comercial",
            sa.String(200),
            nullable=True
        ),

        sa.Column(
            "direccion",
            sa.String(250),
            nullable=True
        ),

        sa.Column(
            "email",
            sa.String(150),
            nullable=True
        ),

        sa.Column(
            "telefono",
            sa.String(20),
            nullable=True
        ),

        sa.Column(
            "activo",
            sa.Boolean(),
            server_default=sa.text("1"),
            nullable=False
        ),

        sa.Column(
            "fecha_creacion",
            sa.DateTime(),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False
        ),

        sa.Column(
            "fecha_actualizacion",
            sa.DateTime(),
            server_default=sa.text(
                "CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP"
            ),
            nullable=False
        ),

        sa.PrimaryKeyConstraint("id"),

        sa.UniqueConstraint(
            "ruc",
            name="uq_empresas_ruc"
        ),

        sa.CheckConstraint(
            "ruc REGEXP '^[0-9]{11}$'",
            name="chk_empresas_ruc"
        ),

        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci"
    )


def downgrade() -> None:
    """Elimina la tabla empresas."""

    op.drop_table("empresas")
