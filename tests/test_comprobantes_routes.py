import unittest
from unittest.mock import Mock, patch

from tests.local_api_client import LocalTestClient
from backend.app.core.database import get_db

from backend.app.main import app


class ComprobantesRoutesTests(unittest.TestCase):
    def test_registra_rutas_crud_bajo_empresa(self):
        rutas = app.openapi()["paths"]

        self.assertIn("/api/v1/empresas/{empresa_id}/comprobantes", rutas)
        self.assertIn("post", rutas["/api/v1/empresas/{empresa_id}/comprobantes"])
        self.assertIn("get", rutas["/api/v1/empresas/{empresa_id}/comprobantes"])

        ruta_detalle = "/api/v1/empresas/{empresa_id}/comprobantes/{comprobante_id}"
        self.assertIn(ruta_detalle, rutas)
        self.assertIn("get", rutas[ruta_detalle])
        self.assertIn("patch", rutas[ruta_detalle])
        self.assertIn("delete", rutas[ruta_detalle])

    def test_expone_rutas_de_importacion_y_previsualizacion(self):
        rutas = app.openapi()["paths"]
        base = "/api/v1/empresas/{empresa_id}/comprobantes/importacion"
        self.assertIn(f"{base}/previsualizar", rutas)
        self.assertIn("post", rutas[f"{base}/previsualizar"])
        self.assertIn(f"{base}/confirmar", rutas)
        self.assertIn("post", rutas[f"{base}/confirmar"])


    def test_confirmacion_recibe_filas_autorizadas_en_formulario(self):
        app.dependency_overrides[get_db] = lambda: Mock()
        try:
            with LocalTestClient(app) as client, patch(
                "backend.app.api.routes.comprobantes.ComprobanteImportService"
            ) as service:
                service.return_value.confirmar.return_value = {"importados": 1, "filas_importadas": [3]}
                url = "/api/v1/empresas/7/comprobantes/importacion/confirmar"
                files = {"archivo": ("lote.csv", b"archivo", "text/csv")}
                response = client.post(url, files=files, data={"filas_autorizadas": "[3]"})
                self.assertEqual(response.status_code, 200, response.text)
                service.return_value.confirmar.assert_called_once_with(7, b"archivo", "lote.csv", [3])
                response = client.post(url, files=files, data={"filas_autorizadas": "null"})
                self.assertEqual(response.status_code, 400, response.text)
                self.assertEqual(service.return_value.confirmar.call_count, 1)
        finally:
            app.dependency_overrides.pop(get_db, None)


if __name__ == "__main__":
    unittest.main()
