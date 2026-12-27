"""Crea configuración SUNAT independiente por empresa.

Revision ID: 9a4c1e7b2d10
Revises: 5fbfd6e9e5ea
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "9a4c1e7b2d10"
down_revision: Union[str, Sequence[str], None] = "5fbfd6e9e5ea"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "empresa_sunat_config",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("empresa_id", sa.Integer(), nullable=False),
        sa.Column("client_id", sa.String(length=100), nullable=False),
        sa.Column("usuario_sol_cifrado", sa.String(length=1000), nullable=False),
        sa.Column("clave_sol_cifrada", sa.String(length=2000), nullable=False),
        sa.Column("client_secret_cifrado", sa.String(length=2000), nullable=False),
        sa.Column(
            "ambiente", sa.String(length=20),
            server_default=sa.text("'produccion'"), nullable=False
        ),
        sa.Column(
            "activo", sa.Boolean(),
            server_default=sa.text("1"), nullable=False
        ),
        sa.Column(
            "fecha_creacion", sa.DateTime(),
            server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False
        ),
        sa.Column(
            "fecha_actualizacion", sa.DateTime(),
            server_default=sa.text(
                "CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP"
            ), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["empresa_id"], ["empresas.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "empresa_id", name="uq_empresa_sunat_empresa"
        ),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
    )
    op.create_index(
        "ix_empresa_sunat_config_empresa_id",
        "empresa_sunat_config",
        ["empresa_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_empresa_sunat_config_empresa_id",
        table_name="empresa_sunat_config",
    )
    op.drop_table("empresa_sunat_config")
