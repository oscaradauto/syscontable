import unittest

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


if __name__ == "__main__":
    unittest.main()
