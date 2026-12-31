import unittest
from base64 import b64decode
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import Mock, patch
from zipfile import ZipFile

from backend.app.services.sire_conciliacion_service import (
    SireConciliacionService, comparar, leer_propuesta, validar_periodo,
)
from backend.app.services.sunat_api_service import SunatApiError


RUC = "20123456789"
PERIODO = "202611"
TICKET = "202603080000084"
PROVEEDOR = "20987654321"


def txt(libro="rvie", *, ruc=RUC, periodo=PERIODO, numero="000001",
        doc=PROVEEDOR, moneda="PEN", total="118.00", tipo="01", fecha="10/11/2026",
        final="", base="100.00", igv="18.00"):
    c = [""] * (34 if libro == "rvie" else 40)
    c[:8] = [ruc, "EMPRESA PRUEBA", periodo, "CAR", fecha, "", tipo, "F001"]
    if libro == "rvie":
        c[8:13] = [numero, final, "6", doc, "CONTRAPARTE"]
        c[14], c[16], c[25], c[26] = base, igv, total, moneda
    else:
        c[9:14] = [numero, final, "6", doc, "CONTRAPARTE"]
        c[14], c[15], c[24], c[25] = base, igv, total, moneda
    return ("|".join(c) + "|\n").encode("utf-8")


def local(numero="1", **kwargs):
    return dict({"id": 1, "tipo": "01", "serie": "F001", "numero": numero,
                 "tipo_documento": "6", "contraparte": PROVEEDOR,
                 "razon_social": "CONTRAPARTE", "fecha_emision": "2026-11-10",
                 "moneda": "PEN", "total": "118.00", "base": "100.00",
                 "igv": "18.00", "estado": "REGISTRADO"}, **kwargs)


def zip_txt(*contents):
    buffer = BytesIO()
    with ZipFile(buffer, "w") as z:
        for i, content in enumerate(contents):
            z.writestr(f"propuesta_{i}.txt", content)
    return buffer.getvalue()


class ParserTests(unittest.TestCase):
    def test_rvie_zip_multiparte_y_nota_negativa(self):
        docs = leer_propuesta([zip_txt(txt(), txt(numero="2", tipo="07", total="-118.00",
                                    base="-100.00", igv="-18.00"))], "rvie", PERIODO, RUC)
        self.assertEqual(len(docs), 2)
        self.assertEqual(docs[1]["total"], "-118.00")
        self.assertEqual(docs[1]["igv"], "-18.00")

    def test_rce_usa_otras_posiciones_y_emisor(self):
        docs = leer_propuesta([txt("rce", fecha="30/10/2026")], "rce", PERIODO, RUC)
        self.assertEqual(docs[0]["numero"], "000001")
        self.assertEqual(docs[0]["fecha_emision"], "2026-10-30")
        self.assertEqual(docs[0]["base"], "100.00")
        self.assertEqual(docs[0]["igv"], "18.00")
        self.assertEqual(docs[0]["contraparte"], PROVEEDOR)

    def test_rechaza_periodo_ruc_archivo_invalido_y_vacio(self):
        for content in (txt(ruc="20111111111"), txt(periodo="202610"), b"bad", b"\n",
                        txt(moneda="123"), txt(total="uno")):
            with self.subTest(content=content[:50]), self.assertRaises(ValueError):
                leer_propuesta([content], "rvie", PERIODO, RUC)
        for periodo in ("202613", "2026/11", "202600", "x"):
            with self.assertRaises(ValueError):
                validar_periodo(periodo)

    def test_compara_solo_local_solo_sunat_y_diferencias(self):
        docs = leer_propuesta([txt()+txt(numero="2")+txt(numero="3")], "rvie", PERIODO, RUC)
        result = comparar(docs, [local(), local("2", id=2, total="120.00"),
                               local("4", id=4), local("9", id=9, fecha_emision="2026-10-10")],
                           "rvie", PERIODO)
        self.assertEqual(result["conteos"], dict(COINCIDE=1, DIFERENTE=1, SOLO_SUNAT=1, SOLO_LOCAL=1, REVISAR=0))
        self.assertEqual(result["total_local"], 3)

    def test_rce_no_confunde_proveedores_y_busca_emision_anterior(self):
        docs = leer_propuesta([txt("rce", fecha="10/10/2026")], "rce", PERIODO, RUC)
        result = comparar(docs, [local(fecha_emision="2026-10-10"),
                               local(id=2, contraparte="20111111111")], "rce", PERIODO)
        self.assertEqual(result["conteos"]["COINCIDE"], 1)
        self.assertEqual(result["conteos"]["SOLO_LOCAL"], 1)

    def test_periodo_explicito_prevalece_y_conflicto_requiere_revision(self):
        docs = leer_propuesta([txt("rce")], "rce", PERIODO, RUC)
        result = comparar(docs, [
            local(periodo_tributario="202612"),
            local("2", id=2, fecha_emision="2026-10-10", periodo_tributario=PERIODO),
            local("3", id=3, periodo_tributario="202612"),
            local("4", id=4),
        ], "rce", PERIODO)
        self.assertEqual(result["conteos"]["REVISAR"], 1)
        self.assertEqual(result["conteos"]["SOLO_LOCAL"], 2)
        self.assertEqual(result["total_local"], 3)

    def test_duplicados_moneda_extranjera_y_rango_no_son_coincidencias(self):
        docs = leer_propuesta([txt()+txt()+txt(numero="2", moneda="USD")+
                               txt(numero="3", final="5")], "rvie", PERIODO, RUC)
        result = comparar(docs, [local(), local("2", id=2, moneda="USD")], "rvie", PERIODO)
        self.assertEqual(result["conteos"]["REVISAR"], 3)
        self.assertEqual(result["conteos"]["COINCIDE"], 0)


class DescargaTests(unittest.TestCase):
    def setUp(self):
        self.db = Mock()
        self.db.get.return_value = SimpleNamespace(id=7, ruc=RUC, activo=True)
        self.db.scalars.return_value = []
        self.svc = SireConciliacionService(self.db)
        self.svc.oauth = Mock()
        self.svc.oauth.obtener_token.return_value = SimpleNamespace(access_token="token")
        self.svc._request_json = Mock()

    def test_solicitudes_diferentes_por_libro(self):
        self.svc._request_json.return_value = {"numTicket": TICKET}
        for libro, endpoint in [("rvie", "exportapropuesta"), ("rce", "exportacioncomprobantepropuesta")]:
            result = self.svc.solicitar(7, libro, PERIODO)
            self.assertEqual(result["ticket"], TICKET)
            self.assertTrue(self.svc._request_json.call_args.args[3].endswith(endpoint))
            self.assertEqual(self.svc._request_json.call_args.kwargs["params"]["codTipoArchivo"], "0")
        self.assertEqual(self.svc._request_json.call_args.kwargs["params"]["codOrigenEnvio"], "2")

    def test_rvie_ruta_alternativa_solo_ante_404_real(self):
        for status in (400, 401, 403, 422, 500):
            self.svc._request_json.reset_mock()
            self.svc._request_json.side_effect = SunatApiError("Error", upstream_status=status)
            with self.assertRaises(SunatApiError):
                self.svc.solicitar(7, "rvie", PERIODO)
            self.assertEqual(self.svc._request_json.call_count, 1)
            self.assertTrue(self.svc._request_json.call_args.args[3].endswith("/exportapropuesta"))
        self.svc._request_json.reset_mock()
        self.svc._request_json.side_effect = [SunatApiError("HTTP 404", upstream_status=404),
                                             {"numTicket": TICKET}]
        self.assertEqual(self.svc.solicitar(7, "rvie", PERIODO)["ticket"], TICKET)
        self.assertTrue(self.svc._request_json.call_args_list[0].args[3].endswith("/exportapropuesta"))
        self.assertTrue(self.svc._request_json.call_args_list[1].args[3].endswith("/exportarpropuesta"))
        self.svc._request_json.reset_mock()
        self.svc._request_json.side_effect = SunatApiError("HTTP 404", upstream_status=404)
        with self.assertRaises(SunatApiError):
            self.svc.solicitar(7, "rce", PERIODO)
        self.assertEqual(self.svc._request_json.call_count, 1)

    def test_libro_presentado_rvie_proceso_23_no_parsea_propuesta(self):
        self.svc._request_json.return_value = {"numTicket": TICKET}
        result = self.svc.solicitar_registro_rvie(7, PERIODO)
        self.assertEqual(result["ticket"], TICKET)
        args, kwargs = self.svc._request_json.call_args
        self.assertTrue(args[3].endswith("/gestionlibro/web/registroslibros/descarga"))
        self.assertEqual(kwargs["params"], {"perTributario": PERIODO, "codOrigenEnvio": "2",
            "codTipoArchivo": "0", "codProceso": "23", "codLibro": "140000"})
        body = zip_txt(b"formato de libro distinto de la propuesta")
        self.svc._request_binary = Mock(return_value=body)
        self.svc._request_json.return_value = self.record(proceso="10")
        with self.assertRaises(SunatApiError):
            self.svc.consultar_registro_rvie(7, PERIODO, TICKET)
        self.svc._request_binary.assert_not_called()
        self.svc._request_json.return_value = self.record(proceso="23")
        result = self.svc.consultar_registro_rvie(7, PERIODO, TICKET)
        self.assertTrue(result["listo"])
        self.assertEqual(result["empresa_id"], 7)
        self.assertEqual(b64decode(result["archivo_b64"]), body)
        self.assertEqual(self.svc._request_binary.call_args.args[3]["codProceso"], "23")
        self.assertNotIn("comparacion", result)
        self.db.scalars.assert_not_called()
        self.db.commit.assert_not_called()

    def test_libro_presentado_rce_proceso_70_y_moneda(self):
        self.svc._request_json.return_value = {"numTicket": TICKET}
        self.assertEqual(self.svc.solicitar_registro_rce(7, PERIODO, "USD")["ticket"], TICKET)
        args, kwargs = self.svc._request_json.call_args
        self.assertTrue(args[3].endswith(f"/rce/ajustesposteriores/web/ajustesposteriores/{PERIODO}/solicitardescarga"))
        self.assertEqual(kwargs["params"], {"codTipoArchivo": "0", "codMoneda": "USD",
            "codProceso": "70", "codOrigen": "2", "lisPeriodos": PERIODO})
        with self.assertRaises(ValueError):
            self.svc.solicitar_registro_rce(7, PERIODO, "EUR")
        body = zip_txt(b"registro RCE")
        self.svc._request_binary = Mock(return_value=body)
        self.svc._request_json.return_value = self.record(proceso="23")
        with self.assertRaises(SunatApiError):
            self.svc.consultar_registro_rce(7, PERIODO, TICKET)
        self.svc._request_json.return_value = self.record(proceso="70", codLibro="140000")
        self.assertFalse(self.svc.consultar_registro_rce(7, PERIODO, TICKET)["listo"])
        self.svc._request_binary.assert_not_called()
        self.svc._request_json.return_value = self.record(proceso="70")
        result = self.svc.consultar_registro_rce(7, PERIODO, TICKET)
        self.assertTrue(result["listo"])
        self.assertEqual(result["libro"], "rce")
        self.assertEqual(b64decode(result["archivo_b64"]), body)
        self.assertEqual(self.svc._request_binary.call_args.args[3]["codProceso"], "70")
        self.assertNotIn("comparacion", result)
        self.db.scalars.assert_not_called()
        self.db.commit.assert_not_called()

    def record(self, estado="06", proceso="10", **kwargs):
        return {"registros": [dict({"numTicket": TICKET, "perTributario": PERIODO,
                "codEstadoProceso": estado, "codProceso": proceso, "desEstadoProceso": "Estado",
                "archivoReporte": [{"nomArchivoReporte": "reporte.zip", "codTipoArchivoReporte": None}]}, **kwargs)]}

    def test_solo_descarga_si_ticket_terminado_correcto(self):
        self.svc._request_binary = Mock(return_value=zip_txt(txt()))
        self.svc._request_json.return_value = self.record("02")
        self.assertFalse(self.svc.consultar(7, "rvie", PERIODO, TICKET)["listo"])
        self.svc._request_binary.assert_not_called()
        self.svc._request_json.return_value = self.record(proceso="2")
        with self.assertRaises(SunatApiError):
            self.svc.consultar(7, "rvie", PERIODO, TICKET)
        self.svc._request_binary.assert_not_called()
        self.svc._request_json.return_value = self.record()
        result = self.svc.consultar(7, "rvie", PERIODO, TICKET)
        self.assertTrue(result["listo"])
        self.assertEqual(result["comparacion"]["conteos"]["SOLO_SUNAT"], 1)
        self.assertEqual(self.svc._request_binary.call_args.args[3]["codTipoArchivoReporte"], "null")
        self.assertEqual(self.svc._request_binary.call_args.args[3]["codLibro"], "140000")
        sql = str(self.db.scalars.call_args.args[0])
        self.assertIn("comprobantes.empresa_id", sql)
        self.assertIn("comprobantes.tipo_operacion", sql)
        self.db.commit.assert_not_called()

    def test_propuesta_incluye_original_solo_para_consulta_de_descarga(self):
        body = zip_txt(txt())
        self.svc._request_binary = Mock(return_value=body)
        self.svc._request_json.return_value = self.record()
        resultado = self.svc.consultar(7, "rvie", PERIODO, TICKET, True)
        self.assertEqual(b64decode(resultado["archivo_b64"]), body)
        self.assertEqual(resultado["extension"], "zip")
        self.assertEqual(resultado["partes"], 1)
        self.assertEqual(resultado["comparacion"]["total_sunat"], 1)
        interno = self.svc.consultar(7, "rvie", PERIODO, TICKET)
        self.assertNotIn("archivo_b64", interno)
        self.db.commit.assert_not_called()

    def test_agrupa_partes_zip_y_txt_sin_modificar_contenido(self):
        body = zip_txt(txt())
        data = txt(numero="2")
        resultado = self.svc._originales([body, data])
        with ZipFile(BytesIO(b64decode(resultado["archivo_b64"]))) as zipfile:
            self.assertEqual(zipfile.read("parte_001.zip"), body)
            self.assertEqual(zipfile.read("parte_002.txt"), data)

    def test_propuesta_vacia_explicita_no_confunde_error_generico(self):
        self.svc._request_json.side_effect = SunatApiError("Sin documentos", 400, ["1070"])
        result = self.svc.solicitar(7, "rvie", PERIODO)
        self.assertTrue(result["listo"])
        self.assertEqual(result["comparacion"]["total_sunat"], 0)
        self.svc._request_json.side_effect = SunatApiError("Error", 400, ["1070", "1006"])
        with self.assertRaises(SunatApiError):
            self.svc.solicitar(7, "rvie", PERIODO)

    def test_empresa_inactiva_se_bloquea_antes_de_consultar(self):
        self.db.get.return_value.activo = False
        with self.assertRaises(ValueError):
            self.svc.solicitar(7, "rce", PERIODO)
        self.svc._request_json.assert_not_called()

    @patch("backend.app.services.sire_conciliacion_service.requests.get")
    def test_binario_renueva_autenticacion_y_limita_tamano(self, request):
        body = zip_txt(txt())
        a, b = Mock(), Mock()
        a.__enter__ = Mock(return_value=a)
        a.__exit__ = Mock(return_value=False)
        a.status_code = 401
        b.__enter__ = Mock(return_value=b)
        b.__exit__ = Mock(return_value=False)
        b.status_code = 200
        b.iter_content.return_value = [body]
        request.side_effect = [a,b,b]
        self.assertEqual(self.svc._request_binary(7,"https://api-sire.sunat.gob.pe/v1/contribuyente/migeigv/libros/rvierce/gestionprocesosmasivos/web/masivo/archivoreporte","token",{},10000),body)
        self.svc.oauth.obtener_token.assert_called_with(7, "sire", force_refresh=True)
        with self.assertRaises(ValueError):
            self.svc._request_binary(7,"https://api-sire.sunat.gob.pe/v1/contribuyente/migeigv/libros/rvierce/gestionprocesosmasivos/web/masivo/archivoreporte","token",{},10)
