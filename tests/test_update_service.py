import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from desktop.app.services import update_service


class UpdateServiceTests(unittest.TestCase):
    @staticmethod
    def _download_response(url, *, text="", content=b""):
        response = Mock(
            status_code=200,
            text=text,
            url=url,
            headers={},
        )
        response.raise_for_status = Mock()
        response.close = Mock()
        response.iter_content = Mock(return_value=[content])
        return response

    @patch("desktop.app.services.update_service.requests.get")
    def test_no_release_means_no_update(self, get):
        response = Mock(status_code=404)
        get.return_value = response
        result = update_service.check_for_update()
        self.assertFalse(result["available"])
        self.assertIn("Todavía no hay", result["message"])

    @patch("desktop.app.services.update_service.VERSION", "1.0.2")
    @patch("desktop.app.services.update_service.requests.get")
    def test_detects_new_stable_release(self, get):
        installer_name = "Syscontable-Setup-1.0.3.exe"
        base_url = (
            "https://github.com/oscaradauto/syscontable/releases/download/"
            "v1.0.3/"
        )
        get.return_value.json.return_value = {
            "tag_name": "v1.0.3",
            "draft": False,
            "prerelease": False,
            "html_url": "https://github.com/oscaradauto/syscontable/releases/tag/v1.0.3",
            "assets": [
                {
                    "name": installer_name,
                    "browser_download_url": base_url + installer_name,
                },
                {
                    "name": installer_name + ".sha256",
                    "browser_download_url": base_url + installer_name + ".sha256",
                },
            ],
        }
        get.return_value.status_code = 200

        result = update_service.check_for_update()

        self.assertTrue(result["available"])
        self.assertEqual(result["latest_version"], "1.0.3")
        self.assertEqual(result["installer"], base_url + installer_name)
        self.assertEqual(
            result["checksum"], base_url + installer_name + ".sha256"
        )

    @patch("desktop.app.services.update_service.requests.get")
    def test_downloads_installer_when_checksum_matches(self, get):
        content = b"installer-binary"
        expected = hashlib.sha256(content).hexdigest()
        base_url = "https://github.com/oscaradauto/syscontable/releases/download/v1.0.3/"
        installer_url = base_url + "setup.exe"
        checksum_url = installer_url + ".sha256"
        get.side_effect = [
            self._download_response(
                checksum_url, text=expected + "  setup.exe"
            ),
            self._download_response(installer_url, content=content),
        ]

        with tempfile.TemporaryDirectory() as temp_dir:
            with patch(
                "desktop.app.services.update_service.tempfile.gettempdir",
                return_value=temp_dir,
            ):
                path = update_service.download_verified_installer(
                    {
                        "installer": installer_url,
                        "checksum": checksum_url,
                        "installer_name": "setup.exe",
                    }
                )

            self.assertTrue(path.is_file())
            self.assertEqual(path.read_bytes(), content)
            self.assertEqual(path.name, "setup.exe")

    @patch("desktop.app.services.update_service.requests.get")
    def test_checksum_mismatch_stops_installation(self, get):
        content = b"unexpected-binary"
        base_url = "https://github.com/oscaradauto/syscontable/releases/download/v1.0.3/"
        installer_url = base_url + "setup.exe"
        checksum_url = installer_url + ".sha256"
        get.side_effect = [
            self._download_response(
                checksum_url, text=("0" * 64) + "  setup.exe"
            ),
            self._download_response(installer_url, content=content),
        ]

        with tempfile.TemporaryDirectory() as temp_dir:
            with patch(
                "desktop.app.services.update_service.tempfile.gettempdir",
                return_value=temp_dir,
            ):
                with self.assertRaises(update_service.UpdateError):
                    update_service.download_verified_installer(
                        {
                            "installer": installer_url,
                            "checksum": checksum_url,
                            "installer_name": "setup.exe",
                        }
                    )

                updates_dir = Path(temp_dir) / "Syscontable" / "updates"
                self.assertFalse((updates_dir / "setup.exe").exists())
                self.assertFalse(
                    (updates_dir / "setup.exe.part").exists()
                )


if __name__ == "__main__":
    unittest.main()
