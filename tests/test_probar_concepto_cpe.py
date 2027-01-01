"""Pruebas del laboratorio sin red, credenciales reales ni MySQL."""
import base64
from contextlib import redirect_stdout
from io import BytesIO, StringIO
import json
import unittest
from unittest.mock import MagicMock, patch
from zipfile import ZipFile

from scripts import probar_concepto_cpe as lab


EMISOR = "20111111111"
RECEPTOR = "20222222222"
ID = (EMISOR, "01", "E001", "1", "2026-11-15")


def ubl(receptor=RECEPTOR, numero="1"):
    return f'''<Invoice xmlns="urn:oasis:names:specification:ubl:schema:xsd:Invoice-2"
       xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"
       xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2">
       <cbc:ID>E001-{numero}</cbc:ID><cbc:IssueDate>2026-11-15</cbc:IssueDate>
       <cbc:InvoiceTypeCode>01</cbc:InvoiceTypeCode>
       <cac:AccountingSupplierParty><cbc:CustomerAssignedAccountID>{EMISOR}</cbc:CustomerAssignedAccountID>
       <cbc:AdditionalAccountID>6</cbc:AdditionalAccountID></cac:AccountingSupplierParty>
       <cac:AccountingCustomerParty><cbc:CustomerAssignedAccountID>{receptor}</cbc:CustomerAssignedAccountID>
       <cbc:AdditionalAccountID>6</cbc:AdditionalAccountID></cac:AccountingCustomerParty>
       <cac:InvoiceLine><cac:Item><cbc:Description>SERVICIO DE PRUEBA</cbc:Description></cac:Item></cac:InvoiceLine>
       </Invoice>'''.encode()


def archivo(*xmls):
    b = BytesIO()
    with ZipFile(b, "w") as z:
        for i, xml in enumerate(xmls):
            z.writestr(f"doc{i}.xml", xml)
    return {"valArchivo": base64.b64encode(b.getvalue()).decode()}


def respuesta(estado, datos):
    r = MagicMock()
    r.__enter__.return_value = r
    r.status_code = estado
    r.headers = {"Content-Type": "application/json"}
    r.iter_content.return_value = [json.dumps(datos).encode()]
    return r


class PruebaConceptoCPETests(unittest.TestCase):
    def test_url_fija_con_identidad_normalizada(self):
        identidad = lab.identidad_compra(EMISOR, "01", "e001", "000001", "2026-11-15")
        self.assertEqual(identidad, ID)
        self.assertEqual(lab.url_candidata(identidad),
                         lab.RUTA + f"/{EMISOR}-01-E001-1-2/02")
        with self.assertRaises(ValueError):
            lab.identidad_compra(EMISOR, "01", "E001/../../", "1", "2026-11-15")

    def test_xml_correcto_con_cdr_adicional(self):
        datos = archivo(ubl(), b"<ApplicationResponse/>")
        self.assertEqual(lab.comprobar_xml(datos, ID, RECEPTOR), "SERVICIO DE PRUEBA")
        self.assertEqual(lab.comprobar_xml({"data": datos}, ID, RECEPTOR), "SERVICIO DE PRUEBA")

    def test_xml_ajeno_o_ambiguo_no_se_acepta(self):
        for datos in (archivo(ubl(receptor="20333333333")), archivo(ubl(numero="2")),
                      archivo(ubl(), ubl()), archivo(ubl(), ubl(numero="2")), archivo(b"<x/>")):
            with self.subTest(datos=datos.keys()), self.assertRaises(ValueError):
                lab.comprobar_xml(datos, ID, RECEPTOR)

    def test_token_solo_referencia_no_autorizacion(self):
        claim = base64.urlsafe_b64encode(json.dumps({"private": {lab.RECURSO: True}}).encode()).decode()
        self.assertTrue(lab.referencia_consultacpe("x." + claim + ".y"))
        self.assertFalse(lab.referencia_consultacpe("no.jwt"))
        self.assertFalse(lab.referencia_consultacpe("x.e30.y"))

    def test_rechazo_no_reintenta_ni_imprime_respuesta(self):
        r = respuesta(403, {"error": "SECRET"})
        salida = StringIO()
        with patch.object(lab.requests, "Session") as sesion, redirect_stdout(salida):
            sesion.return_value.__enter__.return_value.get.return_value = r
            self.assertEqual(lab.probar_descarga("TOKEN_PRIVADO", ID, RECEPTOR), 1)
            llamada = sesion.return_value.__enter__.return_value.get
            llamada.assert_called_once()
            self.assertFalse(llamada.call_args.kwargs["allow_redirects"])
            self.assertTrue(llamada.call_args.kwargs["verify"])
            r.iter_content.assert_not_called()
        self.assertNotIn("SECRET", salida.getvalue())
        self.assertNotIn("TOKEN_PRIVADO", salida.getvalue())

    def test_descarga_200_solo_muestra_concepto_si_se_solicita(self):
        for mostrar in (False, True):
            salida = StringIO()
            with patch.object(lab.requests, "Session") as sesion, redirect_stdout(salida):
                sesion.return_value.__enter__.return_value.get.return_value = respuesta(200, archivo(ubl()))
                self.assertEqual(lab.probar_descarga("TOKEN_PRIVADO", ID, RECEPTOR, mostrar), 0)
                sesion.return_value.__enter__.return_value.get.assert_called_once()
            self.assertEqual("SERVICIO DE PRUEBA" in salida.getvalue(), mostrar)
            self.assertNotIn("TOKEN_PRIVADO", salida.getvalue())

    def test_cancelar_sin_autorizacion_no_llama_red(self):
        entradas = [RECEPTOR, EMISOR, "01", "E001", "1", "2026-11-15", "n"]
        with patch("builtins.input", side_effect=entradas), patch.object(lab.requests, "Session") as sesion:
            self.assertEqual(lab.main(["--probar-descarga"]), 2)
            sesion.assert_not_called()

    def test_token_con_ruta_y_scope_esperados(self):
        salida = StringIO()
        with patch.object(lab.requests, "Session") as sesion, redirect_stdout(salida):
            post = sesion.return_value.__enter__.return_value.post
            post.return_value = respuesta(200, {"access_token": "TOKEN_PRIVADO"})
            self.assertEqual(lab.solicitar_token(RECEPTOR, "USR", "uuid", "CLAVE", "SECRET"), "TOKEN_PRIVADO")
            post.assert_called_once()
            self.assertEqual(post.call_args.args[0], lab.TOKEN_BASE + "/uuid/oauth2/token/")
            self.assertFalse(post.call_args.kwargs["allow_redirects"])
        for texto in ("TOKEN_PRIVADO", "CLAVE", "SECRET"):
            self.assertNotIn(texto, salida.getvalue())


if __name__ == "__main__":
    unittest.main()
