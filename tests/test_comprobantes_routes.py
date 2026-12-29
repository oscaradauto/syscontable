import unittest

from backend.app.main import app


class ComprobantesRoutesTests(unittest.TestCase):
    def test_registra_rutas_crud_bajo_empresa(self):
        rutas = {
            (ruta.path, metodo)
            for ruta in app.routes
            for metodo in getattr(ruta, "methods", set())
        }

        self.assertIn(
            ("/api/v1/empresas/{empresa_id}/comprobantes", "POST"),
            rutas,
        )
        self.assertIn(
            ("/api/v1/empresas/{empresa_id}/comprobantes", "GET"),
            rutas,
        )
        self.assertIn(
            ("/api/v1/empresas/{empresa_id}/comprobantes/{comprobante_id}", "GET"),
            rutas,
        )
        self.assertIn(
            ("/api/v1/empresas/{empresa_id}/comprobantes/{comprobante_id}", "PATCH"),
            rutas,
        )
        self.assertIn(
            ("/api/v1/empresas/{empresa_id}/comprobantes/{comprobante_id}", "DELETE"),
            rutas,
        )


if __name__ == "__main__":
    unittest.main()
