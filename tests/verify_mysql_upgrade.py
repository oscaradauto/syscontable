"""CI-only smoke test: upgrade an empty MySQL test schema from v1.0.5."""
import os
import subprocess
import sys
from decimal import Decimal

from alembic import command
from alembic.migration import MigrationContext
from sqlalchemy import inspect, text

from backend.app.core.database import engine
from backend.app.core.schema_upgrade import migration_config, migration_head
from backend.app.models import Base


PREVIOUS = "f3a8d216c740"
EXPECTED = "e4a9c71b2d60"


def main():
    # This program deliberately creates fixture records. Never use another DB.
    if (os.getenv("GITHUB_ACTIONS") != "true" or os.getenv("APP_ENV") != "test"
            or os.getenv("DATABASE_NAME") != "syscontable_test"
            or engine.url.database != "syscontable_test"
            or engine.url.host != "127.0.0.1"):
        raise RuntimeError("Solo permitido en la base MySQL desechable de CI.")
    if inspect(engine).get_table_names():
        raise RuntimeError("La base de prueba debe empezar vacía.")

    # Reproduce the exact schema used by the previous published release.
    config = migration_config()
    with engine.connect() as conn:
        config.attributes["connection"] = conn
        command.upgrade(config, PREVIOUS)
        assert MigrationContext.configure(conn).get_current_heads() == (PREVIOUS,)
        conn.commit()
    with engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO empresas (id, ruc, razon_social) "
            "VALUES (1, '20123456789', 'EMPRESA FICTICIA CI')"
        ))
        conn.execute(text(
            "INSERT INTO empresa_sunat_config "
            "(empresa_id, client_id, usuario_sol_cifrado, clave_sol_cifrada, client_secret_cifrado) "
            "VALUES (1, 'id-ficticio', 'usuario-ficticio', 'clave-ficticia', 'secreto-ficticio')"
        ))
        conn.execute(text(
            "INSERT INTO comprobantes "
            "(id, empresa_id, tipo_operacion, tipo_comprobante, serie, numero, "
            "tipo_documento_contraparte, numero_documento_contraparte, "
            "razon_social_contraparte, fecha_emision, base_gravada, igv, importe_total) "
            "VALUES (1, 1, 'VENTA', '01', 'F001', '39', '6', '20123456780', "
            "'CLIENTE FICTICIO', '2023-12-15', 100, 18, 118)"
        ))

    # This is the same migration routine invoked automatically by the frozen API.
    for attempt in range(2):
        subprocess.run([sys.executable, "-m", "backend.run_server", "--migrate-only"], check=True)
        with engine.connect() as conn:
            assert MigrationContext.configure(conn).get_current_heads() == (EXPECTED,)
            assert migration_head() == EXPECTED
            inspector = inspect(conn)
            for name, table in Base.metadata.tables.items():
                assert name in inspector.get_table_names(), f"Falta tabla {name}"
                columns = {c["name"] for c in inspector.get_columns(name)}
                assert set(table.columns.keys()) <= columns, f"Faltan columnas en {name}"
            assert conn.execute(text("SELECT razon_social FROM empresas WHERE id=1")).scalar_one() == "EMPRESA FICTICIA CI"
            assert conn.execute(text("SELECT client_id FROM empresa_sunat_config WHERE empresa_id=1")).scalar_one() == "id-ficticio"
            assert conn.execute(text("SELECT client_secret_cifrado FROM empresa_sunat_config WHERE empresa_id=1")).scalar_one() == "secreto-ficticio"
            row = conn.execute(text("SELECT serie, numero, importe_total, identidad FROM comprobantes WHERE id=1")).one()
            assert tuple(row[:3]) == ("F001", "39", Decimal("118.00"))
            assert len(row.identidad) == 64
            assert conn.execute(text("SELECT COUNT(*) FROM comprobantes")).scalar_one() == 1
        print(f"Migración MySQL verificada ({attempt + 1}/2): {PREVIOUS} -> {EXPECTED}; datos conservados.")


if __name__ == "__main__":
    main()
