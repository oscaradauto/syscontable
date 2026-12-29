"""Permite importes negativos y referencia comprobante modificado.

Revision ID: d8f3b6a21c90
Revises: c4e7a91d2b60
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d8f3b6a21c90"
down_revision: Union[str, Sequence[str], None] = "c4e7a91d2b60"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # La restricción anterior impedía registrar notas de crédito con signo negativo.
    op.drop_constraint(
        "chk_comprobantes_importes_no_negativos",
        "comprobantes",
        type_="check",
    )

    # Referencia al comprobante original modificado por una nota de crédito/débito.
    op.add_column(
        "comprobantes",
        sa.Column("tipo_comprobante_modificado", sa.String(length=2), nullable=True),
    )
    op.add_column(
        "comprobantes",
        sa.Column("serie_modificada", sa.String(length=20), nullable=True),
    )
    op.add_column(
        "comprobantes",
        sa.Column("numero_modificado", sa.String(length=20), nullable=True),
    )
    op.add_column(
        "comprobantes",
        sa.Column("fecha_emision_modificada", sa.Date(), nullable=True),
    )

    # Evita referencias parciales: si se informa un dato del documento original,
    # deben informarse también los otros tres.
    op.create_check_constraint(
        "chk_comprobantes_referencia_completa",
        "comprobantes",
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
    )


def downgrade() -> None:
    op.drop_constraint(
        "chk_comprobantes_referencia_completa",
        "comprobantes",
        type_="check",
    )
    op.drop_column("comprobantes", "fecha_emision_modificada")
    op.drop_column("comprobantes", "numero_modificado")
    op.drop_column("comprobantes", "serie_modificada")
    op.drop_column("comprobantes", "tipo_comprobante_modificado")

    # El downgrade restaura la regla anterior y, por tanto, no será posible
    # revertirlo si ya existen comprobantes almacenados con importes negativos.
    op.create_check_constraint(
        "chk_comprobantes_importes_no_negativos",
        "comprobantes",
        "base_gravada >= 0 AND base_exonerada >= 0 "
        "AND base_inafecta >= 0 AND igv >= 0 AND isc >= 0 "
        "AND otros_tributos >= 0 AND otros_cargos >= 0 "
        "AND importe_total >= 0",
    )
