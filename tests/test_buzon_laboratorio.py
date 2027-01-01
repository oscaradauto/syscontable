import importlib.util
import json
import os
import unittest
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

from desktop.app.services import buzon_laboratorio as lab


class BuzonLabTests(unittest.TestCase):
    def test_barrera_detalle_autowrite_y_dominios(self):
        base = f"https://{lab.BUZON_HOST}{lab.BUZON_ROOT}visor/"
        for path, method, tipo in [
            ("obtenerDetalleNotiMen?codigoMensaje=123", "GET", "xhr"),
            ("obtener%44etalleNotiMen", "GET", "document"),
            ("eliminar", "POST", "xhr"), ("actualizar", "GET", "fetch"),
            ("descargarAdjunto", "GET", "document"),
            ("listNotiMenPag", "POST", "xhr"),
        ]:
            self.assertFalse(lab.permitir_solicitud(base + path, method, tipo))
        self.assertFalse(lab.permitir_solicitud(base.replace(lab.BUZON_HOST, "ejemplo.invalid") + "listNotiMenPag", "GET", "xhr"))
        self.assertTrue(lab.permitir_solicitud(base, "GET", "document"))
        self.assertTrue(lab.permitir_solicitud(base + "master", "GET", "document"))
        self.assertTrue(lab.permitir_solicitud(base + "listNotiMenPag?tipoMsj=2", "GET", "fetch"))
        self.assertTrue(lab.permitir_solicitud(base + "ajax/listarCarpetas", "GET", "xhr"))
        self.assertTrue(lab.permitir_solicitud(f"https://{lab.LOGIN_HOST}/login", "POST", "document"))

    def test_interpreta_campos_y_no_infiere_leido(self):
        d = {"total": 4, "records": 85, "rows": [{"codMensaje": 9, "desAsunto": "Aviso\x1b[31m\nprueba", "fecPublica": "01/01/2027", "cantidadArchAdj": 2, "indEstado": 1}]}
        r = lab.interpretar_listado(d, 2, 1)
        self.assertEqual((r.total, r.records), (4, 85))
        self.assertEqual(r.mensajes[0].estado, "1")
        self.assertNotIn("\x1b", r.mensajes[0].asunto)
        self.assertEqual(r.mensajes[0].adjuntos, 2)
        self.assertEqual(lab.interpretar_listado({"rows": []}, 1, 1).mensajes, ())
        for bad in ({}, {"rows": [{"codMensaje": None}]}, {"estadoRespuesta": "error", "rows": []}, None):
            with self.assertRaises(lab.BuzonLabError):
                lab.interpretar_listado(bad, 2, 1)

    def test_parametros_y_origen(self):
        self.assertEqual(lab.parametros_listado(1, 1)["tipoMsj"], "1")
        self.assertEqual(lab.parametros_listado(2, 2)["page"], "2")
        with self.assertRaises(ValueError):
            lab.parametros_listado(2, 5)
        frame = Mock(url="https://ww1.sunat.gob.pe.ejemplo.invalid/ol-ti-itvisornoti/visor/")
        with self.assertRaises(lab.BuzonLabError):
            lab.consultar_pagina(frame, 1, 1)
        frame.evaluate.assert_not_called()

    def test_error_autenticacion_no_se_interpreta_como_buzon_vacio(self):
        frame = Mock(url=f"https://{lab.BUZON_HOST}{lab.BUZON_ROOT}visor/")
        for respuesta in ({"status": 401}, {"status": 200, "invalid": True}, {"status": 0}):
            frame.evaluate.return_value = respuesta
            with self.assertRaises(lab.BuzonLabError):
                lab.consultar_pagina(frame, 2, 1)

    def test_diagnostico_no_publica_credenciales_ni_urls(self):
        error = RuntimeError("Page.goto net::ERR_CONNECTION_RESET https://ejemplo.invalid/?clave=no-publicar")
        self.assertEqual(lab.categoria_error_navegador(error), "ERR_CONNECTION_RESET")
        self.assertEqual(lab.categoria_error_navegador(RuntimeError("fill('no-publicar')")), "INTERACCION_NO_COMPLETADA")
        self.assertEqual(lab.origen_diagnostico(Mock(url="https://api-seguridad.sunat.gob.pe/login?token=no-publicar")), lab.LOGIN_HOST)
        self.assertNotIn("no-publicar", lab.origen_diagnostico(Mock(url="https://ejemplo.invalid/?token=no-publicar")))

    @unittest.skipUnless(importlib.util.find_spec("playwright"), "Playwright opcional")
    def test_navegacion_no_reintenta_ni_ignora_error_tls(self):
        from playwright.sync_api import Error
        page = Mock(url=lab.MENU_URL)
        page.goto.side_effect = Error("Page.goto: net::ERR_CERT_AUTHORITY_INVALID")
        with self.assertRaises(Error):
            lab._navegar_portal(page, lab.MENU_URL, visible=True)
        page.goto.assert_called_once_with(lab.MENU_URL, wait_until="commit", timeout=45000)
        page.goto.reset_mock()
        page.goto.side_effect = Error("Page.goto: net::ERR_ABORTED")
        page.url = f"https://{lab.LOGIN_HOST}/login"
        lab._navegar_portal(page, lab.MENU_URL, visible=False)
        page.goto.assert_called_once_with(lab.MENU_URL, wait_until="commit", timeout=45000)

    def test_metodo_no_se_reconoce_en_origen_ajeno_o_sin_dos_opciones(self):
        frame = Mock(url="https://api-seguridad.sunat.gob.pe.ejemplo.invalid/login")
        page = Mock(frames=[frame])
        self.assertIsNone(lab._metodo_autenticacion(page))
        frame.get_by_text.assert_not_called()
        frame.url = f"https://{lab.LOGIN_HOST}/login"
        # Título presente, opción con código ausente, opción sin código presente.
        with patch.object(lab, "_unico_visible", side_effect=[Mock(), None, Mock()]):
            self.assertIsNone(lab._metodo_autenticacion(page))
        frame.get_by_role.assert_not_called()

    @unittest.skipUnless(importlib.util.find_spec("playwright"), "Playwright opcional")
    def test_seleccion_default_una_vez_y_opcion_segura_manual(self):
        frame = Mock(url=f"https://{lab.LOGIN_HOST}/login")
        control = Mock()
        control.is_enabled.return_value = True
        page = Mock()
        etapa = Mock()

        def iterar(condicion, *_):
            for _ in range(3):
                if condicion():
                    return True
            return None

        with patch.object(lab, "_esperar", side_effect=iterar), \
             patch.object(lab, "_metodo_autenticacion", side_effect=[(frame, control), (frame, control), None]), \
             patch.object(lab, "_menu_autenticado", return_value=True):
            self.assertTrue(lab._esperar_menu_sol(page, visible=True, preferir_sin_codigo=True, etapa=etapa))
        control.click.assert_called_once_with(timeout=10000, no_wait_after=True)
        control.reset_mock()
        with patch.object(lab, "_esperar", side_effect=iterar), \
             patch.object(lab, "_metodo_autenticacion", side_effect=[(frame, control), (frame, control), None]), \
             patch.object(lab, "_menu_autenticado", return_value=True):
            self.assertTrue(lab._esperar_menu_sol(page, visible=True, preferir_sin_codigo=False, etapa=etapa))
        control.click.assert_not_called()
        control.is_enabled.return_value = False
        with patch.object(lab, "_esperar", side_effect=iterar), \
             patch.object(lab, "_metodo_autenticacion", return_value=(frame, control)), \
             patch.object(lab, "_menu_autenticado", return_value=False):
            self.assertFalse(lab._esperar_menu_sol(page, visible=True, preferir_sin_codigo=True, etapa=etapa))
        control.click.assert_not_called()

    @patch.object(lab, "sleep")
    def test_paginacion_acotada_se_detiene_en_repeticion(self, _):
        def fake(frame, tipo, pagina):
            return lab.Listado(tipo, pagina, 25, 1, (lab.Mensaje("1", "Aviso", "", 0, ""),))
        with patch.object(lab, "consultar_pagina", side_effect=fake) as call:
            self.assertEqual(len(lab.consultar_bandejas(object(), 4)), 4)
            self.assertEqual(call.call_count, 4)


@unittest.skipUnless(os.environ.get("SYSCONTABLE_BUZON_E2E") == "1" and importlib.util.find_spec("playwright"), "Prueba opcional con Playwright y Edge")
class BuzonBrowserOfflineTests(unittest.TestCase):
    def test_navegacion_y_listado_en_navegador_real_con_portal_simulado(self):
        from playwright.sync_api import sync_playwright
        fake_ruc = "20999999999"
        seen = []
        logged_in = False
        metodo_pendiente = False
        elecciones = []
        # Interceptar absolutamente todo tráfico: este test nunca llama a SUNAT.
        def mock_portal(route):
            nonlocal logged_in, metodo_pendiente
            req = route.request
            p = urlsplit(req.url)
            seen.append((p.hostname, p.path, req.method))
            response = ""
            if p.hostname == lab.MENU_HOST and p.path == lab.MENU_PATH:
                if req.method == "POST":
                    formulario = parse_qs(req.post_data or "")
                    if formulario.get("metodo") == ["sin"] and metodo_pendiente:
                        elecciones.append("sin")
                        logged_in = True
                        metodo_pendiente = False
                    elif formulario.get("ruc") == [fake_ruc]:
                        metodo_pendiente = True
                if metodo_pendiente:
                    response = f'''<h1>Método de Autenticación</h1>
                    <form method="POST" action="{lab.MENU_URL}">
                    <button name="metodo" value="con"><span>Continuar con código seguro</span><small>Mayor protección</small></button>
                    <button name="metodo" value="sin"><span>Continuar sin código</span><small>Acceso directo</small></button>
                    </form>'''
                elif not logged_in:
                    response = f'<script>location.replace("https://{lab.LOGIN_HOST}/login")</script>'
                elif "action=buzon" in p.query:
                    response = f'<iframe src="https://{lab.BUZON_HOST}{lab.BUZON_ROOT}visor/"></iframe>'
                else:
                    response = f'<p>Bienvenido</p><p>RUC: {fake_ruc}</p><a>Buzón Electrónico</a>'
            elif p.hostname == lab.LOGIN_HOST:
                response = f'''<form method="POST" action="{lab.MENU_URL}">
                <input name="ruc" placeholder="RUC"><input name="usuario" placeholder="Usuario">
                <input name="clave" type="password" placeholder="Contraseña">
                <button type="submit">Iniciar sesión</button></form>'''
            elif p.hostname == lab.BUZON_HOST and p.path == lab.BUZON_ROOT + "visor/":
                response = '''<p>Buzon</p><script>
                fetch('obtenerDetalleNotiMen?codigoMensaje=99').catch(()=>{});
                fetch('actualizar', {method:'POST'}).catch(()=>{});
                </script>'''
            elif p.hostname == lab.BUZON_HOST and p.path == lab.LIST_PATH:
                tipo = int(parse_qs(p.query)["tipoMsj"][0])
                route.fulfill(status=200, content_type="application/json", body=json.dumps({"rows": [{"codMensaje": tipo, "desAsunto": "Prueba sintética"}], "records": 1}))
                return
            else:
                route.abort()
                return
            route.fulfill(status=200, content_type="text/html; charset=utf-8", body=response)

        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="msedge", headless=True)
            try:
                context = browser.new_context(service_workers="block", accept_downloads=False)
                context.route("**/*", mock_portal)
                bloqueos = lab.instalar_barrera(context)
                etapas = []
                frame, identity = lab.conectar_sol(context.new_page(), fake_ruc, "FICTICIO", "solo-prueba-sintetica", progreso=etapas.append)
                self.assertIn("Enviando credenciales una sola vez", etapas)
                self.assertIn("Abriendo visor del buzón con barrera de lectura", etapas)
                self.assertIn("Seleccionando Continuar sin código (opción ofrecida por SUNAT)", etapas)
                self.assertEqual(elecciones, ["sin"])
                self.assertTrue(identity)
                resultados = lab.consultar_bandejas(frame)
                self.assertEqual([r.tipo for r in resultados], [2, 1])
                self.assertEqual([len(r.mensajes) for r in resultados], [1, 1])
                self.assertGreaterEqual(bloqueos["detalle"], 1)
                self.assertGreaterEqual(bloqueos["otros"], 1)
                self.assertFalse(any("obtenerDetalle" in r[1] or "actualizar" in r[1] for r in seen))
                context.close()
            finally:
                browser.close()


if __name__ == "__main__":
    unittest.main()
