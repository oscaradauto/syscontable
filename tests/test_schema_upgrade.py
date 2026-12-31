import unittest
from unittest.mock import MagicMock, patch

from backend.app.core.schema_upgrade import (
    SchemaUpgradeError, migration_head, upgrade_database,
)


class SchemaUpgradeTests(unittest.TestCase):
    def setUp(self):
        self.engine = MagicMock()
        self.engine.url.database = "syscontable_test"
        self.connection = self.engine.connect.return_value.__enter__.return_value
        self.connection.execute.return_value.scalar.return_value = 1

    def run_upgrade(self, current, tables):
        with patch("backend.app.core.schema_upgrade.inspect") as inspect_mock, \
             patch("backend.app.core.schema_upgrade.MigrationContext") as context, \
             patch("backend.app.core.schema_upgrade.command.upgrade") as upgrade:
            inspect_mock.return_value.get_table_names.return_value = tables
            context.configure.return_value.get_current_heads.side_effect = [
                current, (migration_head(),)
            ]
            revision = upgrade_database(self.engine)
            return revision, upgrade

    def test_chain_has_expected_head(self):
        self.assertEqual(migration_head(), "e4a9c71b2d60")

    def test_cpe_migration_adds_table_without_modifying_existing_rows(self):
        from importlib import import_module
        from alembic.migration import MigrationContext
        from alembic.operations import Operations
        from sqlalchemy import create_engine, inspect, text
        migration = import_module(
            "backend.migrations.versions.a6c2e9b4d710_configuracion_cpe_independiente")
        engine = create_engine("sqlite+pysqlite:///:memory:")
        try:
            with engine.begin() as connection:
                connection.execute(text("CREATE TABLE empresas (id INTEGER PRIMARY KEY)"))
                connection.execute(text("CREATE TABLE empresa_sunat_config (empresa_id INTEGER, client_id VARCHAR(36))"))
                connection.execute(text("INSERT INTO empresas VALUES (7)"))
                connection.execute(text("INSERT INTO empresa_sunat_config VALUES (7, 'id-sire-ficticio')"))
                with Operations.context(MigrationContext.configure(connection)):
                    migration.upgrade()
                    self.assertIn("empresa_sunat_cpe_config", inspect(connection).get_table_names())
                    self.assertEqual(connection.execute(text("SELECT client_id FROM empresa_sunat_config")).scalar(),
                                     "id-sire-ficticio")
                    connection.execute(text("INSERT INTO empresa_sunat_cpe_config VALUES (7, 'id-cpe-ficticio', 'cifrado-ficticio')"))
                    with self.assertRaisesRegex(RuntimeError, "existen configuraciones CPE"):
                        migration.downgrade()
        finally:
            engine.dispose()

    def test_upgrade_from_previous_release(self):
        revision, upgrade = self.run_upgrade(("9a4c1e7b2d10",), ["empresas", "empresa_sunat_config"])
        self.assertEqual(revision, migration_head())
        config, target = upgrade.call_args.args
        self.assertEqual(target, "head")
        self.assertIs(config.attributes["connection"], self.connection)

    def test_idempotent_when_already_current(self):
        _, upgrade = self.run_upgrade((migration_head(),), ["empresas"])
        upgrade.assert_not_called()

    def test_new_empty_database(self):
        _, upgrade = self.run_upgrade((), [])
        upgrade.assert_called_once()

    def test_existing_unversioned_database_refused(self):
        with self.assertRaisesRegex(SchemaUpgradeError, "sin una revisión"):
            self.run_upgrade((), ["empresas"])

    def test_unknown_revision_refused(self):
        with self.assertRaisesRegex(SchemaUpgradeError, "no es compatible"):
            self.run_upgrade(("future_version",), ["empresas"])

    def test_lock_contention_refused(self):
        self.connection.execute.return_value.scalar.return_value = 0
        with self.assertRaisesRegex(SchemaUpgradeError, "en curso"):
            upgrade_database(self.engine)


class PackagedHealthTests(unittest.TestCase):
    def test_only_packaged_backend_reports_version(self):
        from tests.local_api_client import LocalTestClient
        from backend.app.main import app
        client = LocalTestClient(app)
        self.assertNotIn("packaged_version", client.get("/api/v1/health").json())
        app.state.packaged_version = "1.0.4"
        try:
            self.assertEqual(client.get("/api/v1/health").json()["packaged_version"], "1.0.4")
        finally:
            del app.state.packaged_version

    def test_desktop_refuses_old_backend(self):
        from desktop.app.services import backend_lifecycle
        with patch.object(backend_lifecycle.sys, "frozen", True, create=True), \
             patch.object(backend_lifecycle.sys, "_MEIPASS", "/tmp", create=True), \
             patch.object(backend_lifecycle.Path, "is_file", return_value=True), \
             patch.object(backend_lifecycle, "_health", return_value={"status": "ok"}), \
             patch.object(backend_lifecycle.subprocess, "Popen") as popen:
            with self.assertRaisesRegex(RuntimeError, "puerto 8000"):
                backend_lifecycle.start_packaged_backend()
            popen.assert_not_called()
