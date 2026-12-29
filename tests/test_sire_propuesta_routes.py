import unittest
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient
from backend.app.main import app
from backend.app.core.database import get_db
from backend.app.services.sunat_api_service import SunatApiError


class SireRoutesTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        app.dependency_overrides[get_db] = lambda: Mock()
        self.path = "/api/v1/empresas/7/sunat/sire/rvie/202611/propuesta"

    def tearDown(self):
        app.dependency_overrides.pop(get_db, None)
        self.client.close()

    @patch("backend.app.api.routes.sire_propuestas.SireConciliacionService")
    def test_ticket_rutas_y_error_sunat(self, service):
        inst = service.return_value
        inst.solicitar.return_value = {"ticket": "202603080000084", "listo": False}
        response = self.client.post(self.path + "/tickets")
        self.assertEqual(response.status_code, 200)
        inst.solicitar.assert_called_once_with(7, "rvie", "202611")
        inst.consultar.side_effect = SunatApiError("Error SUNAT", 502)
        self.assertEqual(self.client.get(self.path+"/tickets/202603080000084").status_code, 502)
        self.assertEqual(self.client.post(self.path.replace("rvie","otro")+"/tickets").status_code, 422)

    @patch("backend.app.api.routes.sire_propuestas.SireConciliacionService")
    def test_archivo_rechaza_extension_y_delega_con_empresa(self, service):
        inst = service.return_value
        inst.comparar_archivo.return_value = {"filas": []}
        response = self.client.post(self.path+"/comparar-archivo", files={"archivo": ("a.xls", b"x")})
        self.assertEqual(response.status_code, 400)
        inst.comparar_archivo.assert_not_called()
        response = self.client.post(self.path+"/comparar-archivo", files={"archivo": ("a.txt", b"test")})
        self.assertEqual(response.status_code, 200)
        inst.comparar_archivo.assert_called_once_with(7, "rvie", "202611", b"test")

    @patch("backend.app.api.routes.sire_propuestas.SireConciliacionService")
    def test_registro_rvie_rutas_separadas(self, service):
        inst = service.return_value
        inst.solicitar_registro_rvie.return_value = {"ticket": "202603080000084", "listo": False}
        path = self.path.replace("/propuesta", "/registro")
        self.assertEqual(self.client.post(path + "/tickets").status_code, 200)
        inst.solicitar_registro_rvie.assert_called_once_with(7, "202611")
        inst.consultar_registro_rvie.return_value = {"listo": False}
        self.assertEqual(self.client.get(path + "/tickets/202603080000084").status_code, 200)
        inst.consultar_registro_rvie.assert_called_once_with(7, "202611", "202603080000084")
        inst.solicitar.assert_not_called()

    @patch("backend.app.api.routes.sire_propuestas.SireConciliacionService")
    def test_registro_rce_moneda_y_rutas_separadas(self, service):
        inst = service.return_value
        inst.solicitar_registro_rce.return_value = {"ticket": "202603080000084", "listo": False}
        path = self.path.replace("/propuesta", "/registro").replace("rvie", "rce")
        self.assertEqual(self.client.post(path + "/tickets?moneda=EUR").status_code, 422)
        inst.solicitar_registro_rce.assert_not_called()
        self.assertEqual(self.client.post(path + "/tickets?moneda=USD").status_code, 200)
        inst.solicitar_registro_rce.assert_called_once_with(7, "202611", "USD")
        inst.consultar_registro_rce.return_value = {"listo": False}
        self.assertEqual(self.client.get(path + "/tickets/202603080000084").status_code, 200)
        inst.consultar_registro_rce.assert_called_once_with(7, "202611", "202603080000084")
        inst.solicitar.assert_not_called()
