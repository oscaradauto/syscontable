"""Origen SIRE e identidad por proveedor; conserva las filas existentes."""
from alembic import op
import sqlalchemy as sa

from backend.app.core.identidad_comprobante import clave_comprobante, huella_clave

revision = "c9d4a21e8b60"
down_revision = "b7c3e19a5420"
branch_labels = None
depends_on = None


def upgrade():
    conn = op.get_bind()
    rows = conn.execute(sa.text("SELECT id, empresa_id, tipo_operacion, tipo_comprobante, serie, numero, numero_documento_contraparte FROM comprobantes")).all()
    claves, datos = {}, []
    for r in rows:
        h = huella_clave(clave_comprobante(r.tipo_operacion, r.tipo_comprobante, r.serie, r.numero, r.numero_documento_contraparte))
        key = (r.empresa_id, h)
        if key in claves:
            raise RuntimeError(f"Revisar comprobantes locales duplicados por identidad: IDs {claves[key]} y {r.id}. No se eliminaron registros.")
        claves[key] = r.id
        datos.append({"id": r.id, "h": h})
    # DDL MySQL puede quedar parcialmente aplicada; permitir reanudar.
    columnas = {c["name"] for c in sa.inspect(conn).get_columns("comprobantes")}
    if "identidad" not in columnas:
        op.add_column("comprobantes", sa.Column("identidad", sa.String(64), nullable=True))
    if "fuente_sire" not in columnas:
        op.add_column("comprobantes", sa.Column("fuente_sire", sa.JSON(), nullable=True))
    if datos:
        conn.execute(sa.text("UPDATE comprobantes SET identidad=:h, fecha_actualizacion=fecha_actualizacion WHERE id=:id"), datos)
    op.alter_column("comprobantes", "identidad", existing_type=sa.String(64), nullable=False)
    indices = {i["name"] for i in sa.inspect(conn).get_unique_constraints("comprobantes")}
    if "uq_comprobantes_identidad_empresa" not in indices:
        op.create_unique_constraint("uq_comprobantes_identidad_empresa", "comprobantes", ["empresa_id", "identidad"])
    if "uq_comprobantes_documento_empresa" in indices:
        op.drop_constraint("uq_comprobantes_documento_empresa", "comprobantes", type_="unique")
    checks = {c["name"]: c["sqltext"] for c in sa.inspect(conn).get_check_constraints("comprobantes")}
    if "chk_comprobantes_origen" in checks and "SIRE" not in checks["chk_comprobantes_origen"]:
        op.drop_constraint("chk_comprobantes_origen", "comprobantes", type_="check")
        checks.pop("chk_comprobantes_origen")
    if "chk_comprobantes_origen" not in checks:
        op.create_check_constraint("chk_comprobantes_origen", "comprobantes", "origen IN ('MANUAL', 'EXCEL', 'CSV', 'XML', 'SIRE')")


def downgrade():
    raise RuntimeError("No se revierte automáticamente una identidad contable que admite proveedores distintos.")
