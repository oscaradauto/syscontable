import hashlib
import unittest
from unittest.mock import Mock, patch

from desktop.app.services import update_service


class UpdateServiceTests(unittest.TestCase):
    @patch("desktop.app.services.update_service.requests.get")
    def test_no_release_means_no_update(self, get):
        response = Mock(status_code=404)
        get.return_value = response
        result = update_service.check_for_update()
        self.assertFalse(result["available"])
        self.assertIn("Todavía no hay", result["message"])

    @patch("desktop.app.services.update_service.requests.get")
    def test_detects_new_stable_release(self, get):
        installer_name = "Syscontable-Setup-1.0.1.exe"
        get.return_value.json.return_value = {
            "tag_name": "v1.0.1",
            "draft": False,
            "prerelease": False,
            "html_url": "https://github.com/oscaradauto/syscontable/releases/tag/v1.0.1",
            "assets": [
                {"name": installer_name, "browser_download_url": "https://example.test/app.exe"},
                {"name": installer_name + ".sha256", "browser_download_url": "https://example.test/app.exe.sha256"},
            ],
        }
        get.return_value.status_code = 200
        result = update_service.check_for_update()
        self.assertTrue(result["available"])
        self.assertEqual(result["latest_version"], "1.0.1")

    @patch("desktop.app.services.update_service.requests.get")
    def test_rejects_installer_with_invalid_checksum(self, get):
        content = b"installer-binary"
        expected = hashlib.sha256(content).hexdigest()
        installer_response = Mock(content=content)
        checksum_response = Mock(text=expected + "  setup.exe")
        get.side_effect = [installer_response, checksum_response]
        update = {
            "installer": "https://example.test/setup.exe",
            "checksum": "https://example.test/setup.exe.sha256",
            "installer_name": "setup.exe",
        }
        with patch("desktop.app.services.update_service.Path.write_bytes") as write_bytes:
            with patch("desktop.app.services.update_service.Path.mkdir"):
                path = update_service.download_verified_installer(update)
        write_bytes.assert_called_once_with(content)
        self.assertEqual(path.name, "setup.exe")

    @patch("desktop.app.services.update_service.requests.get")
    def test_checksum_mismatch_stops_installation(self, get):
        get.side_effect = [
            Mock(content=b"unexpected-binary"),
            Mock(text=("0" * 64) + "  setup.exe"),
        ]
        update = {
            "installer": "https://example.test/setup.exe",
            "checksum": "https://example.test/setup.exe.sha256",
            "installer_name": "setup.exe",
        }
        with self.assertRaises(update_service.UpdateError):
            update_service.download_verified_installer(update)


if __name__ == "__main__":
    unittest.main()
