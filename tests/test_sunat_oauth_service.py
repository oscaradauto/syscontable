import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from backend.app.services.sunat_oauth_service import (
    SunatOAuthError,
    SunatOAuthService,
)


class FakeDatabase:
    def get(self, _model, _empresa_id):
        return SimpleNamespace(ruc="20123456789", activo=True)

    def commit(self):
        raise AssertionError("La prueba OAuth no debe persistir cambios.")


class SunatOAuthCredentialTests(unittest.TestCase):
    def setUp(self):
        self.db = FakeDatabase()
        self.service = SunatOAuthService(self.db)
        self.service.repository = Mock()
        self.service.repository.get_by_empresa_id.return_value = (
            SimpleNamespace(
                client_id="client-id-prueba",
                activo=True,
                ambiente="produccion",
            )
        )

    @patch("backend.app.services.sunat_oauth_service.requests.post")
    def test_prueba_credenciales_sin_guardar_y_devuelve_token(self, post):
        post.return_value = Mock(
            status_code=200,
            json=lambda: {
                "access_token": "token-de-prueba",
                "token_type": "Bearer",
                "expires_in": 3600,
            },
        )

        token = self.service.probar_credenciales(
            empresa_id=3,
            servicio="sire",
            usuario_sol="usuario-sol",
            clave_sol="clave-sol",
            client_secret="client-secret",
        )

        self.assertEqual(token.access_token, "token-de-prueba")
        self.assertEqual(token.expires_in, 3600)
        _, kwargs = post.call_args
        self.assertEqual(kwargs["data"]["username"], "20123456789usuario-sol")
        self.assertEqual(kwargs["data"]["password"], "clave-sol")
        self.assertEqual(kwargs["data"]["client_secret"], "client-secret")

    @patch("backend.app.services.sunat_oauth_service.requests.post")
    def test_error_oauth_muestra_codigo_y_detalle_sin_exponer_secretos(self, post):
        post.return_value = Mock(
            status_code=401,
            json=lambda: {
                "error": "invalid_client",
                "error_description": "Credencial rechazada: client-secret",
            },
        )

        with self.assertRaises(SunatOAuthError) as context:
            self.service.probar_credenciales(
                empresa_id=3,
                servicio="sire",
                usuario_sol="usuario-sol",
                clave_sol="clave-sol",
                client_secret="client-secret",
            )

        message = str(context.exception)
        self.assertEqual(context.exception.status_code, 401)
        self.assertIn("invalid_client", message)
        self.assertIn("[oculto]", message)
        self.assertNotIn("client-secret", message)
        self.assertNotIn("clave-sol", message)

    @patch("backend.app.services.sunat_oauth_service.requests.post")
    def test_consulta_cpe_no_envia_credenciales_sol(self, post):
        post.return_value = Mock(
            status_code=200,
            json=lambda: {
                "access_token": "token-cpe",
                "token_type": "Bearer",
                "expires_in": 1800,
            },
        )

        self.service.probar_credenciales(
            empresa_id=3,
            servicio="consulta_cpe",
            usuario_sol="usuario-sol",
            clave_sol="clave-sol",
            client_secret="client-secret",
        )

        _, kwargs = post.call_args
        self.assertNotIn("username", kwargs["data"])
        self.assertNotIn("password", kwargs["data"])
        self.assertEqual(
            kwargs["data"]["grant_type"], "client_credentials"
        )


if __name__ == "__main__":
    unittest.main()
