import unittest
from base64 import b64decode
from unittest.mock import Mock, patch
import requests

from backend.app.services.sire_tus import metadata, cargar_zip_propuesta, URL
from tests.sire_tus_simulado import simular_carga_zip
from backend.app.services.sunat_api_service import SunatApiError
from tests.test_sire_conciliacion_service import zip_txt, RUC, PERIODO, TICKET


class TusTests(unittest.TestCase):
    def setUp(self):
        self.nombre = f"{RUC}-CPF-{PERIODO}-01.zip"
        self.data = zip_txt(b"datos de prueba")
        self.http = Mock()
        self.http.post.return_value.status_code = 201
        self.http.post.return_value.headers = {"Location": URL + "/id-1"}
        self.http.patch.return_value.status_code = 200
        self.http.patch.return_value.headers = {"Upload-Offset": str(len(self.data))}
        self.http.patch.return_value.json.return_value = {"numTicket": TICKET}

    def carga(self):
        return simular_carga_zip("mock-token", RUC, "rce", PERIODO, "REEMPLAZAR",
                                     self.nombre, self.data, http=self.http)

    @patch("requests.Session.request")
    def test_transporte_productivo_bloqueado(self, request):
        for adapter in (None, requests, self.http):
            with self.subTest(adapter=type(adapter).__name__), self.assertRaises(SunatApiError) as ctx:
                cargar_zip_propuesta("mock-token", RUC, "rce", PERIODO, "REEMPLAZAR",
                                     self.nombre, self.data, http=adapter)
            self.assertEqual(ctx.exception.status_code, 403)
        request.assert_not_called()
        self.http.post.assert_not_called()
        self.http.patch.assert_not_called()

    def test_metadatos_procesos_distintos(self):
        for libro, accion, proceso in (("rvie", "REEMPLAZAR", "3"), ("rce", "REEMPLAZAR", "61"),
                                        ("rce", "COMPLEMENTAR", "1")):
            result = dict(item.split(" ", 1) for item in metadata(RUC, libro, PERIODO, accion, self.nombre).split(","))
            self.assertEqual(b64decode(result["codProceso"]).decode(), proceso)
            self.assertEqual(b64decode(result["codOrigenEnvio"]).decode(), "2")

    def test_carga_con_offsets_y_ticket(self):
        self.assertEqual(self.carga(), TICKET)
        self.assertEqual(self.http.patch.call_args.kwargs["data"], self.data)
        self.assertFalse(self.http.patch.call_args.kwargs["allow_redirects"])

    def test_rechaza_location_ajena(self):
        self.http.post.return_value.headers = {"Location": "https://example.com/upload"}
        with self.assertRaises(SunatApiError):
            self.carga()
        self.http.patch.assert_not_called()

    def test_offset_erroneo_no_reintenta(self):
        self.http.patch.return_value.headers = {"Upload-Offset": "0"}
        with self.assertRaises(SunatApiError):
            self.carga()
        self.http.patch.assert_called_once()

    def test_timeout_no_reintenta(self):
        self.http.patch.side_effect = requests.Timeout()
        with self.assertRaises(SunatApiError):
            self.carga()
        self.http.post.assert_called_once()
        self.http.patch.assert_called_once()
