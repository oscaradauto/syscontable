"""Ruta local protegida; no se invoca SUNAT ni MySQL."""
import unittest
from unittest.mock import Mock, patch

from backend.app.core.database import get_db
from backend.app.main import app
from tests.local_api_client import LocalTestClient

PAYLOAD = {"numRuc": "20987654321", "codComp": "01", "numeroSerie": "f001",
           "numero": "00000012", "fechaEmision": "15/12/2026", "monto": "150,50"}


class CpeRouteTests(unittest.TestCase):
    def setUp(self):
        self.db = Mock()
        app.dependency_overrides[get_db] = lambda: self.db
        self.addCleanup(app.dependency_overrides.pop, get_db, None)
        self.client = LocalTestClient(app)
        self.addCleanup(self.client.close)
        self.path = "/api/v1/empresas/7/sunat/consulta-cpe"

    @patch("backend.app.api.routes.sunat_connection.SunatApiService")
    def test_envia_empresa_activa_y_payload_normalizado(self, service):
        service.return_value.validar_comprobante.return_value = {
            "success": True, "data": {"estadoCp": "1"}}
        response = self.client.post(self.path, json=PAYLOAD)
        self.assertEqual(response.status_code, 200, response.text)
        service.return_value.validar_comprobante.assert_called_once_with(
            7, dict(PAYLOAD, numeroSerie="F001", numero=12, monto="150.50"))

    @patch("backend.app.api.routes.sunat_connection.SunatApiService")
    def test_monto_obligatorio_y_validacion_antes_de_sunat(self, service):
        no_amount = dict(PAYLOAD)
        del no_amount["monto"]
        for datos in (no_amount, dict(PAYLOAD, monto="NaN"),
                      dict(PAYLOAD, numero=True), dict(PAYLOAD, fechaEmision="31/02/2026"),
                      dict(PAYLOAD, codComp="99"), dict(PAYLOAD, campo_ajeno="x")):
            response = self.client.post(self.path, json=datos)
            self.assertEqual(response.status_code, 422, response.text)
        service.assert_not_called()

    @patch("backend.app.api.routes.sunat_connection.SunatApiService")
    def test_api_local_sin_clave_no_consulta(self, service):
        with LocalTestClient(app, authorized=False) as client:
            self.assertEqual(client.post(self.path, json=PAYLOAD).status_code, 401)
        service.assert_not_called()


if __name__ == "__main__":
    unittest.main()
