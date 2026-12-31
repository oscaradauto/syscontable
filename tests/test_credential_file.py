"""Todos los datos de prueba son ficticios; nunca se usa el archivo personal."""
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

from desktop.app.services.credential_file import (
    Credentials, CredentialFileError, find_credentials, update_credentials,
)

HEADER = "RUC\t\tUSUARIO\t\tCLAVE_SOL\tCLIENT_ID\t\t\tCLIENT_SECRET\t"
FIRST = Credentials("20123456789", "prueba01", "clave-demo-1",
                    "11111111-1111-4111-8111-111111111111", "secreto-demo-1")
SECOND = Credentials("20111111111", "prueba02", "clave-demo-2",
                     "22222222-2222-4222-8222-222222222222", "secreto-demo-2")


class CredentialFileTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "credenciales.txt"
        self.original = (HEADER + "\r\n" + FIRST.as_line()).encode("utf-8")
        self.path.write_bytes(self.original)

    def test_read_exact_ruc_without_modifying_file(self):
        self.assertEqual(find_credentials(self.path, FIRST.ruc), FIRST)
        self.assertIsNone(find_credentials(self.path, SECOND.ruc))
        self.assertEqual(self.path.read_bytes(), self.original)
        self.assertNotIn(FIRST.client_secret, repr(FIRST))

    def test_append_preserves_existing_line_and_windows_newline(self):
        self.assertTrue(update_credentials(self.path, SECOND))
        self.assertEqual(self.path.read_bytes(), self.original + b"\r\n" + SECOND.as_line().encode() + b"\r\n")
        self.assertEqual(find_credentials(self.path, SECOND.ruc), SECOND)
        self.assertFalse(update_credentials(self.path, SECOND))

    def test_update_only_selected_ruc_with_utf8_bom(self):
        existing = "\ufeff" + HEADER + "\n" + FIRST.as_line() + "\n" + SECOND.as_line()
        self.path.write_bytes(existing.encode("utf-8"))
        changed = Credentials(FIRST.ruc, "usuario-nuevo", "clave-nueva", FIRST.client_id, "secreto-nuevo")
        self.assertTrue(update_credentials(self.path, changed))
        self.assertEqual(self.path.read_bytes(), existing.replace(FIRST.as_line(), changed.as_line()).encode("utf-8"))
        self.assertEqual(find_credentials(self.path, SECOND.ruc), SECOND)

    def test_duplicate_or_bad_rows_rejected_without_secret_in_message(self):
        for raw in (self.original + b"\r\n" + FIRST.as_line().encode(),
                    self.original + b"\r\n" + b"20111111111\tsecret-row",
                    b"header incorrecto", b"\xff"):
            self.path.write_bytes(raw)
            with self.subTest(raw_length=len(raw)), self.assertRaises(CredentialFileError) as error:
                update_credentials(self.path, SECOND)
            self.assertNotIn(FIRST.client_secret, str(error.exception))
            self.assertNotIn("secret-row", str(error.exception))
            self.assertEqual(self.path.read_bytes(), raw)

    def test_failed_atomic_replace_preserves_original(self):
        with patch("desktop.app.services.credential_file.os.replace", side_effect=OSError("error")):
            with self.assertRaises(CredentialFileError):
                update_credentials(self.path, SECOND)
        self.assertEqual(self.path.read_bytes(), self.original)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_rejects_multiline_fields(self):
        with self.assertRaises(CredentialFileError):
            Credentials(FIRST.ruc, FIRST.usuario_sol, "clave\tno válida", FIRST.client_id, FIRST.client_secret)


if __name__ == "__main__":
    unittest.main()
