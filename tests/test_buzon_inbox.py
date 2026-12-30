"""Pruebas aisladas del listado SOL, sin red ni datos tributarios reales."""
import json
import unittest
from urllib.parse import parse_qs, urlsplit

from desktop.app.services.buzon_inbox import (
    InboxError, LIST_PATH, MAX_BYTES, is_inbox_frame, list_path,
    parse_page, start_script, poll_script, cancel_script,
)

RUC = "20123456789"
TICKET = "a" * 32


def example():
    return {"total": 4, "records": 85, "rows": [
        {"codMensaje": 123, "desAsunto": "Aviso ficticio",
         "fecPublica": "12/11/2026 10:00:00", "cantidadArchAdj": 1,
         "indEstado": 1, "msjMensaje": "No mostrar"}
    ]}


class BuzonInboxTests(unittest.TestCase):
    def test_parametros_y_codificacion(self):
        path = list_path(2, 3, "' &tipoMsj=1 #")
        parts = urlsplit(path)
        self.assertEqual(parts.path, LIST_PATH)
        self.assertFalse(parts.netloc or parts.fragment)
        self.assertEqual(parse_qs(parts.query, keep_blank_values=True), {
            "tipoMsj": ["2"], "codCarpeta": ["00"], "codEtiqueta": [""],
            "page": ["3"], "des_asunto": ["' &tipoMsj=1 #"],
            "codMensaje": [""], "tipoOrden": ["NADA"],
        })
        self.assertIn("tipoMsj=1", list_path(1, 1))

    def test_parametros_invalidos(self):
        for args in [(True, 1, ""), (3, 1, ""), (1, 0, ""),
                     (1, 1.5, ""), (1, 100001, ""), (1, 1, "a" * 201)]:
            with self.subTest(args=args), self.assertRaises(InboxError):
                list_path(*args)

    def test_origen_y_ruta(self):
        self.assertTrue(is_inbox_frame("https://ww1.sunat.gob.pe/ol-ti-itvisornoti/visor/"))
        for url in (
            "http://ww1.sunat.gob.pe/ol-ti-itvisornoti/",
            "https://ww1.sunat.gob.pe.fake.test/ol-ti-itvisornoti/",
            "https://ww1.sunat.gob.pe@fake.test/ol-ti-itvisornoti/",
            "https://fake@ww1.sunat.gob.pe/ol-ti-itvisornoti/",
            "https://ww1.sunat.gob.pe:444/ol-ti-itvisornoti/",
            "https://ww1.sunat.gob.pe/otra-app",
        ):
            with self.subTest(url=url):
                self.assertFalse(is_inbox_frame(url))

    def test_listado_paginas_y_campos(self):
        result = parse_page(json.dumps(example()), 1, RUC)
        self.assertEqual((result.records, result.pages), (85, 4))
        row = result.rows[0]
        self.assertEqual((row.codigo, row.asunto, row.fecha, row.adjuntos),
                         ("123", "Aviso ficticio", "12/11/2026 10:00:00", 1))
        self.assertFalse(hasattr(row, "indEstado"))
        self.assertNotIn("No mostrar", repr(row))

    def test_vacio_es_distinto_de_error(self):
        result = parse_page('{"records":0,"total":0,"rows":[]}', 1, RUC)
        self.assertEqual(result.rows, ())
        for raw in ["", "<html>Login</html>", "{}", '{"rows":[]}', "null",
                    "x" * (MAX_BYTES + 1)]:
            with self.assertRaises(InboxError):
                parse_page(raw, 1, RUC)

    def test_ruc_distinto_no_muestra_listado(self):
        data = example()
        data["codUsuario"] = "20999999999"
        with self.assertRaisesRegex(InboxError, "RUC activo"):
            parse_page(json.dumps(data), 1, RUC)
        data["codUsuario"] = RUC
        self.assertEqual(len(parse_page(json.dumps(data), 1, RUC).rows), 1)

    def test_campos_malformados_y_duplicados(self):
        for field, value in [("codMensaje", "x"), ("desAsunto", None),
                             ("cantidadArchAdj", -1), ("cantidadArchAdj", True),
                             ("fecPublica", None)]:
            data = example()
            data["rows"][0][field] = value
            with self.subTest(field=field), self.assertRaises(InboxError):
                parse_page(json.dumps(data), 1, RUC)
        data = example()
        data["rows"] *= 2
        with self.assertRaises(InboxError):
            parse_page(json.dumps(data), 1, RUC)
        with self.assertRaises(InboxError):
            parse_page(json.dumps(example()), 5, RUC)

    def test_script_consulta_solo_listado_mismo_origen(self):
        script = start_script(TICKET, 2, 1, "asunto")
        for literal in (LIST_PATH, 'method: "GET"', 'credentials: "same-origin"',
                        'redirect: "error"', 'location.origin !==', 'AbortController'):
            self.assertIn(literal, script)
        for literal in ("document.cookie", "obtenerDetalleNotiMen", "localStorage",
                        'method: "POST"', "updateLeido", "Client Secret"):
            self.assertNotIn(literal, script)
        self.assertIn("delete globalThis[key]", poll_script(TICKET))
        self.assertIn("state.ctl.abort()", cancel_script(TICKET))
        with self.assertRaises(InboxError):
            start_script("not-a-ticket", 2, 1, "")
