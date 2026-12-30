import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from backend.app.schemas.sunat_connection import SunatCpeValidationInput
from backend.app.services.sunat_api_service import SunatApiError, SunatApiService


class FakeDatabase:
    def get(self, _model, _empresa_id):
        return SimpleNamespace(ruc="20123456789", activo=True)


class FakeOAuth:
    def __init__(self):
        self.calls = []

    def obtener_token(self, empresa_id, servicio, force_refresh=False):
        self.calls.append((empresa_id, servicio, force_refresh))
        token = "token-renovado" if force_refresh else "token-inicial"
        return SimpleNamespace(access_token=token)


class SunatApiServiceTests(unittest.TestCase):
    def setUp(self):
        self.service = SunatApiService(FakeDatabase())
        self.service.oauth = FakeOAuth()

    @patch("backend.app.services.sunat_api_service.requests.request")
    def test_consultar_periodos_rce_usa_endpoint_oficial(self, request):
        request.return_value = Mock(
            status_code=200,
            json=lambda: {"numEjercicio": "2026", "lisPeriodos": []},
        )

        result = self.service.consultar_periodos_sire(7, "rce")

        self.assertEqual(result["numEjercicio"], "2026")
        args, kwargs = request.call_args
        self.assertEqual(args[0], "GET")
        self.assertTrue(args[1].endswith("/omisos/080000/periodos"))
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer token-inicial")
        self.assertIsNone(kwargs["params"])

    @patch("backend.app.services.sunat_api_service.requests.request")
    def test_consultar_periodos_acepta_respuesta_en_lista(self, request):
        periodos = [{"perTributario": "202601", "codEstado": "1"}]
        request.return_value = Mock(status_code=200, json=lambda: periodos)

        result = self.service.consultar_periodos_sire(7, "rvie")

        self.assertEqual(result, periodos)

    @patch("backend.app.services.sunat_api_service.requests.request")
    def test_consulta_cpe_envia_numero_ruc_emisor(self, request):
        request.return_value = Mock(
            status_code=200,
            json=lambda: {"success": True, "data": {"estadoCp": "1", "estadoRuc": "00", "condDomiRuc": "00"}},
        )
        payload = {
            "numRuc": "20987654321",
            "codComp": "01",
            "numeroSerie": "F001",
            "numero": 123,
            "fechaEmision": "15/12/2026",
            "monto": 150.50,
        }

        result = self.service.validar_comprobante(7, payload)

        self.assertTrue(result["success"])
        args, kwargs = request.call_args
        self.assertEqual(args[0], "POST")
        self.assertTrue(args[1].endswith("/20123456789/validarcomprobante"))
        self.assertEqual(kwargs["json"]["numRuc"], "20987654321")
        self.assertEqual(result["data"]["estadoCp"], "1")
        self.assertEqual(self.service.oauth.calls, [(7, "consulta_cpe", False)])
        self.assertFalse(kwargs["allow_redirects"])

    @patch("backend.app.services.sunat_api_service.requests.request")
    def test_renueva_token_una_vez_si_sunat_responde_401(self, request):
        request.side_effect = [
            Mock(status_code=401, json=lambda: {}),
            Mock(status_code=200, json=lambda: {"success": True, "data": {"estadoCp": "1"}}),
        ]

        result = self.service.validar_comprobante(
            7,
            {
                "numRuc": "20987654321",
                "codComp": "01",
                "numeroSerie": "F001",
                "numero": 123,
                "fechaEmision": "15/12/2026",
            },
        )

        self.assertTrue(result["success"])
        self.assertEqual(request.call_count, 2)
        self.assertEqual(
            request.call_args_list[1].kwargs["headers"]["Authorization"],
            "Bearer token-renovado",
        )
        self.assertEqual(
            self.service.oauth.calls,
            [(7, "consulta_cpe", False), (7, "consulta_cpe", True)],
        )

    @patch("backend.app.services.sunat_api_service.requests.request")
    def test_error_sunat_sin_json_conserva_http_real(self, request):
        request.return_value = Mock(status_code=404, json=Mock(side_effect=ValueError("html")))
        with self.assertRaises(SunatApiError) as ctx:
            self.service.consultar_periodos_sire(7, "rvie")
        self.assertEqual(ctx.exception.upstream_status, 404)
        self.assertIn("HTTP 404", str(ctx.exception))
        self.assertNotIn("html", str(ctx.exception))
        self.assertFalse(request.call_args.kwargs["allow_redirects"])

    @patch("backend.app.services.sunat_api_service.requests.request")
    def test_error_sunat_con_codigo_y_token_oculto(self, request):
        request.return_value = Mock(status_code=422, json=lambda: {
            "errors": [{"cod": "1139", "msg": "Proceso no permitido token-inicial"}]})
        with self.assertRaises(SunatApiError) as ctx:
            self.service.consultar_periodos_sire(7, "rvie")
        self.assertEqual(ctx.exception.status_code, 400)
        self.assertEqual(ctx.exception.upstream_status, 422)
        self.assertEqual(ctx.exception.error_codes, ("1139",))
        self.assertIn("HTTP 422", str(ctx.exception))
        self.assertIn("1139", str(ctx.exception))
        self.assertNotIn("token-inicial", str(ctx.exception))

    @patch("backend.app.services.sunat_api_service.requests.request")
    def test_sire_bloquea_mutaciones_destinos_ajenos_y_cuerpos(self, request):
        from backend.app.services.sunat_api_service import SUNAT_SIRE_API_URL
        base = SUNAT_SIRE_API_URL + "/v1/contribuyente/migeigv/libros"
        consulta = base + "/rvierce/padron/web/omisos/140000/periodos"
        for method, url, body in (
            ("POST", consulta, {}),
            ("PATCH", consulta, None),
            ("GET", consulta, {"dato": "local"}),
            ("GET", base + "/rvie/propuesta/web/propuesta/202611/aceptapropuesta", None),
            ("GET", "https://example.com/consulta", None),
            ("GET", consulta + "?malicioso=1", None),
        ):
            with self.subTest(method=method, url=url), self.assertRaises(SunatApiError) as ctx:
                self.service._request_json(7, "sire", method, url, "falso", json=body)
            self.assertEqual(ctx.exception.status_code, 403)
        request.assert_not_called()
        self.assertEqual(self.service.oauth.calls, [])

    @patch("backend.app.services.sunat_api_service.requests.request")
    def test_cpe_rechaza_respuesta_incompleta(self, request):
        for payload in ([], {"success": True}, {"success": "true", "data": {"estadoCp": "1"}}):
            request.return_value = Mock(status_code=200, json=lambda: payload)
            with self.subTest(payload=payload), self.assertRaises(SunatApiError):
                self.service.validar_comprobante(7, {})

    @patch("backend.app.services.sunat_api_service.requests.request")
    def test_cpe_no_reenvia_token_ni_campos_ajenos(self, request):
        request.return_value = Mock(status_code=200, json=lambda: {
            "success": True, "message": "token-inicial",
            "access_token": "token-inicial",
            "data": {"estadoCp": 2, "estadoRuc": "00", "condDomiRuc": "12",
                     "observaciones": ["Revisar token-inicial"], "extra": "dato privado"}
        })
        result = self.service.validar_comprobante(7, {})
        self.assertEqual(result["data"]["estadoCp"], "2")
        self.assertEqual(result["data"]["observaciones"], ["Revisar [oculto]"])
        self.assertNotIn("token-inicial", str(result))
        self.assertNotIn("extra", result["data"])
        self.assertNotIn("access_token", result)

    @patch("backend.app.services.sunat_api_service.requests.request")
    def test_cpe_success_false_no_equivale_a_comprobante_valido(self, request):
        request.return_value = Mock(status_code=200, json=lambda: {
            "success": False, "message": "Datos inconsistentes", "errorCode": "123",
            "data": {"estadoCp": "1"}
        })
        result = self.service.validar_comprobante(7, {})
        self.assertEqual(result, {"success": False, "message": "Datos inconsistentes", "errorCode": "123"})

    @patch("backend.app.services.sunat_api_service.requests.request")
    def test_cpe_no_permite_otro_endpoint_o_metodo(self, request):
        url = "https://api.sunat.gob.pe/v1/contribuyente/contribuyentes/20123456789/validarcomprobante"
        for metodo, destino in (("GET", url), ("POST", url + "/otro"), ("POST", "https://example.com")):
            with self.subTest(metodo=metodo, destino=destino), self.assertRaises(SunatApiError):
                self.service._request_json(7, "consulta_cpe", metodo, destino, "falso")
        request.assert_not_called()

    def test_schema_cpe_valida_datos_y_fecha(self):
        data = SunatCpeValidationInput.model_validate({
            "numRuc": "20987654321",
            "codComp": "01",
            "numeroSerie": "F001",
            "numero": 123,
            "fechaEmision": "15/12/2026",
            "monto": 150.50,
        })
        self.assertEqual(data.num_ruc, "20987654321")


if __name__ == "__main__":
    unittest.main()
