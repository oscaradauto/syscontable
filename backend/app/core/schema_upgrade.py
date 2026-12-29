"""Actualización incremental de la base local incluida en el instalador."""
import hashlib
from pathlib import Path
import sys

from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text

from backend.app.core.database import engine


class SchemaUpgradeError(RuntimeError):
    """No es seguro iniciar la API con el esquema actual."""


def migration_config():
    root = Path(sys._MEIPASS) if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[3]
    directory = root / "backend" / "migrations"
    if not (directory / "env.py").is_file() or not (directory / "versions").is_dir():
        raise SchemaUpgradeError("No se encontraron las migraciones incluidas en el instalador.")
    config = Config()
    config.set_main_option("script_location", str(directory).replace("%", "%%"))
    return config


def migration_head():
    return ScriptDirectory.from_config(migration_config()).get_current_head()


def upgrade_database(db_engine=engine):
    """Solo upgrade; nunca stamp, downgrade ni recreación de tablas existentes."""
    config = migration_config()
    scripts = ScriptDirectory.from_config(config)
    head = scripts.get_current_head()
    known = {rev.revision for rev in scripts.walk_revisions()}
    lock = "syscontable:" + hashlib.sha256(
        (db_engine.url.database or "").encode()
    ).hexdigest()[:48]
    with db_engine.connect() as connection:
        acquired = connection.execute(text("SELECT GET_LOCK(:name, 30)"), {"name": lock}).scalar()
        if acquired != 1:
            raise SchemaUpgradeError("Otra actualización de la base está en curso.")
        try:
            current = MigrationContext.configure(connection).get_current_heads()
            tables = set(inspect(connection).get_table_names()) - {"alembic_version"}
            if not current and tables:
                raise SchemaUpgradeError("La base contiene tablas sin una revisión Alembic registrada. Requiere revisión manual.")
            if len(current) > 1 or any(rev not in known for rev in current):
                raise SchemaUpgradeError("La revisión de la base no es compatible con este instalador.")
            # Las consultas previas abren una transacción implícita. Alembic debe
            # gestionar y confirmar sus propias transacciones de migración.
            connection.commit()
            if current != (head,):
                config.attributes["connection"] = connection
                command.upgrade(config, "head")
            if MigrationContext.configure(connection).get_current_heads() != (head,):
                raise SchemaUpgradeError("No se alcanzó la revisión esperada.")
            return head
        finally:
            connection.rollback()
            connection.execute(text("SELECT RELEASE_LOCK(:name)"), {"name": lock})
            connection.commit()
