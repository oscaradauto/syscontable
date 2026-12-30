"""Regresión de la protección local, sin MySQL, credenciales SOL ni red."""
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock, patch

from backend.app.core.local_auth import (
    KEY_HEADER, get_local_api_key, local_api_url, local_host_header, valid_local_key,
)


class LocalCredentialTests(unittest.TestCase):
    def test_key_creation_is_private_stable_and_atomic(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "security" / "key"
            with ThreadPoolExecutor(max_workers=8) as pool:
                keys = list(pool.map(lambda _: get_local_api_key(path), range(16)))
            self.assertEqual(len(set(keys)), 1)
            self.assertRegex(keys[0], r"^[0-9a-f]{64}$")
            self.assertEqual(get_local_api_key(path), keys[0])
            self.assertEqual(list(path.parent.iterdir()), [path])
            if os.name != "nt":
                self.assertEqual(path.stat().st_mode & 0o077, 0)
            self.assertTrue(valid_local_key(keys[0], keys[0]))
            self.assertFalse(valid_local_key("incorrect", keys[0]))

    def test_key_not_silently_replaced_if_invalid(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "key"
            path.write_text("invalid", encoding="ascii")
            if os.name != "nt":
                path.chmod(0o600)
            with self.assertRaises(ValueError):
                get_local_api_key(path)
            self.assertEqual(path.read_text(), "invalid")

    def test_destinations_local_only(self):
        for url in ("http://127.0.0.1:8000", "http://localhost:8001", "http://[::1]:8000"):
            self.assertEqual(local_api_url(url), url)
        for url in ("https://example.com:8000", "http://192.168.1.1:8000",
                    "http://127.0.0.1:8000@evil.example:80",
                    "http://localhost.evil.example:8000", "http://127.0.0.1:8000/other"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                local_api_url(url)
        self.assertFalse(local_host_header("evil.example"))
        self.assertFalse(local_host_header("127.0.0.1:99999"))



class LocalDesktopTests(unittest.TestCase):
    @patch("desktop.app.services.sunat_api_client.get_local_api_key", return_value="a" * 64)
    def test_desktop_adds_key_disables_proxy_and_redirects(self, get_key):
        from desktop.app.services.sunat_api_client import SunatApiClient, SunatApiError
        api = SunatApiClient("http://127.0.0.1:8000")
        self.assertFalse(api.session.trust_env)
        with patch.object(api.session, "request") as request:
            request.return_value = Mock(status_code=200, content=b"[]", ok=True)
            request.return_value.json.return_value = []
            self.assertEqual(api.listar_empresas(), [])
            self.assertEqual(request.call_args.kwargs["headers"][KEY_HEADER], "a" * 64)
            self.assertFalse(request.call_args.kwargs["allow_redirects"])
            request.return_value.status_code = 307
            with self.assertRaisesRegex(SunatApiError, "redirección"):
                api.listar_empresas()

    @patch("desktop.app.services.sunat_api_client.get_local_api_key")
    def test_remote_backend_rejected_before_key_read_or_request(self, get_key):
        from desktop.app.services.sunat_api_client import SunatApiClient, SunatApiError
        api = SunatApiClient("http://example.com:8000")
        with patch.object(api.session, "request") as request, self.assertRaises(SunatApiError):
            api.probar_conexion(7, "sire", {"client_secret": "falso"})
        get_key.assert_not_called()
        request.assert_not_called()


class LocalMiddlewareTests(unittest.TestCase):
    def setUp(self):
        from backend.app.main import app
        from backend.app.core.database import get_db
        from tests.local_api_client import LocalTestClient
        self.app, self.get_db, self.client_class = app, get_db, LocalTestClient
        self.db = Mock(side_effect=AssertionError("No acceder a MySQL"))
        self.app.dependency_overrides[get_db] = self.db
        self.addCleanup(self.app.dependency_overrides.pop, get_db, None)

    def test_rejects_anonymous_reads_writes_and_sunat_before_db(self):
        with self.client_class(self.app, authorized=False) as client:
            casos = [
                ("GET", "/api/v1/empresas/"),
                ("POST", "/api/v1/empresas/"),
                ("GET", "/api/v1/empresas/7/comprobantes"),
                ("GET", "/api/v1/empresas/7/sunat/sire/periodos"),
                ("POST", "/api/v1/empresas/7/sunat/sire/rvie/202611/propuesta/tickets"),
                ("PUT", "/api/v1/empresas/7/sunat"),
                ("DELETE", "/api/v1/empresas/7"),
            ]
            for method, path in casos:
                with self.subTest(method=method, path=path):
                    self.assertEqual(client.request(method, path).status_code, 401)
            self.assertEqual(client.get("/api/v1/empresas/", headers={KEY_HEADER: "b"*64}).status_code, 401)
            self.assertEqual(client.get("/api/v1/health").status_code, 200)
        self.db.assert_not_called()

    def test_rejects_tcp_peer_off_machine_and_untrusted_host(self):
        with self.client_class(self.app, client=("192.0.2.10", 50000)) as client:
            self.assertEqual(client.get("/api/v1/empresas/").status_code, 403)
        with self.client_class(self.app) as client:
            self.assertEqual(client.get("/api/v1/empresas/", headers={"Host": "evil.example"}).status_code, 403)
        self.db.assert_not_called()

    def test_authorized_read_reaches_existing_route_and_no_cache(self):
        self.app.dependency_overrides[self.get_db] = lambda: Mock()
        with self.client_class(self.app) as client, patch(
                "backend.app.api.routes.empresas.EmpresaService") as service:
            service.return_value.get_all.return_value = []
            response = client.get("/api/v1/empresas/")
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json(), [])
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            service.return_value.get_all.assert_called_once()

    def test_debug_never_exposes_stack_trace(self):
        from backend.app.core.database import engine
        self.assertFalse(self.app.debug)
        self.assertTrue(engine.hide_parameters)
