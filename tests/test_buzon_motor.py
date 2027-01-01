"""Pruebas de fase 2. Todas las respuestas y credenciales son sintéticas."""
import importlib.util
import json
import os
import unittest
from contextlib import contextmanager
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

from desktop.app.services import buzon_laboratorio as lab
from desktop.app.services import buzon_motor as motor
from desktop.app.services.buzon_preparacion import CredencialesBuzon


RUC = "20999999999"
URL_VISOR = f"https://{lab.BUZON_HOST}{lab.BUZON_ROOT}visor/master"


def fila(codigo):
    return lab.Mensaje(str(codigo), "Sintético", "01/01/2027", 0, "1")


def pagina(tipo, n, records, total, codigos):
    return lab.Listado(tipo, n, records, total, tuple(map(fila, codigos)))


class BandejasTests(unittest.TestCase):
    def test_conteo_verificado_en_varias_paginas_y_vacia(self):
        frame = Mock()
        with patch.object(lab, "consultar_pagina", side_effect=[
            pagina(2, 1, 3, 2, [1, 2]), pagina(2, 2, 3, 2, [3]),
        ]):
            r = motor.recuperar_bandeja(frame, 2)
        self.assertEqual([x.codigo for x in r.registros], ["1", "2", "3"])
        self.assertEqual(r.paginas, 2)
        with patch.object(lab, "consultar_pagina", return_value=pagina(1, 1, 0, 0, [])):
            self.assertEqual(motor.recuperar_bandeja(frame, 1).registros, ())

    def test_falla_si_repite_cambia_o_corta_antes_de_terminar(self):
        ejemplos = [
            [pagina(2, 1, None, None, [])],
            [pagina(2, 1, 2, 1, [1])],
            [pagina(2, 1, 1, 2, [1])],
            [pagina(2, 1, 3, 2, [1, 2]), pagina(2, 2, 3, 2, [2])],
            [pagina(2, 1, 2, 2, [1]), pagina(2, 2, 3, 2, [2])],
            [pagina(2, 1, 2, 2, [1]), pagina(2, 2, 2, 2, [])],
            [pagina(2, 1, 1, 1, [1, 1])],
        ]
        for ejemplo in ejemplos:
            with self.subTest(ejemplo=ejemplo), patch.object(lab, "consultar_pagina", side_effect=ejemplo):
                with self.assertRaises(lab.BuzonLabError):
                    motor.recuperar_bandeja(Mock(), 2)

    def test_limite_no_es_exito(self):
        with patch.object(lab, "consultar_pagina", return_value=pagina(2, 1, 2, 2, [1])):
            with self.assertRaises(lab.BuzonLabError):
                motor.recuperar_bandeja(Mock(), 2, paginas_maximas=1)


class IdentidadTests(unittest.TestCase):
    def test_solo_observa_ruc_del_listado_oficial_exitoso(self):
        identidad = motor.IdentidadVisor(RUC)
        req = Mock(url=f"https://{lab.BUZON_HOST}{lab.LIST_PATH}",
                   method="GET", resource_type="xhr", frame=Mock(url=URL_VISOR))
        req.header_value.return_value = RUC
        response = Mock(request=req, status=401)
        identidad.observar(response)
        self.assertFalse(identidad.confirmada)
        response.status = 200
        req.url = "https://ejemplo.invalid" + lab.LIST_PATH
        identidad.observar(response)
        req.header_value.assert_not_called()
        req.url = f"https://{lab.BUZON_HOST}{lab.LIST_PATH}"
        identidad.observar(response)
        self.assertTrue(identidad.confirmada)
        req.header_value.assert_called_once_with("x-ruc")
        identidad.verificar(False)
        req.header_value.return_value = "20111111111"
        identidad.observar(response)
        with self.assertRaises(lab.BuzonLabError):
            identidad.verificar(True)

    def test_sin_evidencia_se_detiene(self):
        with self.assertRaises(lab.BuzonLabError):
            motor.IdentidadVisor(RUC).verificar(False)

    def test_barrera_fase2(self):
        politica = motor.PoliticaLectura()
        req = Mock(url="https://api-seguridad.sunat.gob.pe/login", method="POST", resource_type="document")
        self.assertTrue(politica(req))
        req.url = "https://sunat.gob.pe.ejemplo.invalid/login"
        self.assertFalse(politica(req))
        req.url = "http://api-seguridad.sunat.gob.pe/login"
        self.assertFalse(politica(req))
        politica.sesion_autenticada = True
        req.url = "https://api-seguridad.sunat.gob.pe/login"
        self.assertFalse(politica(req))
        req.method, req.url = "GET", URL_VISOR
        self.assertTrue(politica(req))
        req.url = URL_VISOR.replace("master", "descargarAdjunto")
        self.assertFalse(politica(req))


class MotorTests(unittest.TestCase):
    def setUp(self):
        self.credenciales = CredencialesBuzon(7, RUC, "PRUEBA", "solo-sintetica")
        self.eventos = []
        self.pw = Mock()
        self.contexto = self.pw.chromium.launch.return_value.new_context.return_value
        self.frame = Mock()
        self.patcher = patch.dict(os.environ, {"DEBUG": "", "PWDEBUG": ""})
        self.patcher.start()
        self.addCleanup(self.patcher.stop)

    @contextmanager
    def iniciar(self):
        yield self.pw

    def conectar(self, page, ruc, usuario, clave, **kwargs):
        self.assertEqual((ruc, usuario, clave), (RUC, "PRUEBA", "solo-sintetica"))
        kwargs["autenticado"]()
        self.assertEqual(self.credenciales.clave_sol, "")
        return self.frame, True

    def ejecutar(self, **kwargs):
        return motor.consultar_buzon(
            self.credenciales, empresa_id=7, ruc=RUC, emitir=self.eventos.append,
            _iniciar_playwright=self.iniciar, **kwargs)

    def test_exito_emite_100_solo_al_cerrar_y_no_reusa_clave(self):
        def emitir(evento):
            if evento.porcentaje == 100:
                self.contexto.close.assert_called_once()
            self.eventos.append(evento)
        with patch.object(lab, "conectar_sol", side_effect=self.conectar), \
             patch.object(lab, "consultar_pagina", side_effect=[
                pagina(2, 1, 1, 1, [10]), pagina(1, 1, 0, 0, []),
             ]):
            r = motor.consultar_buzon(self.credenciales, empresa_id=7, ruc=RUC,
                                     emitir=emitir, _iniciar_playwright=self.iniciar)
        self.assertEqual(sorted(set(e.porcentaje for e in self.eventos)), [0, 20, 40, 60, 80, 100])
        self.assertEqual(r.empresa_id, 7)
        self.assertEqual(len(r.notificaciones.registros), 1)
        self.assertEqual(r.mensajes.registros, ())
        self.pw.chromium.launch.assert_called_once_with(channel="msedge", headless=True, timeout=30000, chromium_sandbox=True)
        self.assertEqual(self.credenciales.clave_sol, "")

    def test_fallo_red_no_reintenta_no_filtra_datos_y_cierra(self):
        with patch.object(lab, "conectar_sol", side_effect=RuntimeError(
                "Page.goto net::ERR_CONNECTION_RESET https://privado.invalid/?clave=solo-sintetica")):
            with self.assertRaises(motor.MotorBuzonError) as e:
                self.ejecutar()
        self.assertIn("ERR_CONNECTION_RESET", str(e.exception))
        self.assertNotIn("solo-sintetica", str(e.exception))
        self.assertEqual(e.exception.completadas, 1)
        self.assertEqual(max(x.porcentaje for x in self.eventos), 20)
        self.pw.chromium.launch.assert_called_once()
        self.contexto.close.assert_called_once()
        self.assertEqual(self.credenciales.clave_sol, "")

    def test_reset_antes_del_formulario_permite_reintento_explicito_sin_enviar(self):
        def reset_inicial(*args, **kwargs):
            kwargs["progreso"]("Abriendo menú SOL")
            raise RuntimeError("Page.goto net::ERR_CONNECTION_RESET")
        with patch.object(lab, "conectar_sol", side_effect=reset_inicial):
            with self.assertRaises(motor.MotorBuzonError) as e:
                self.ejecutar(conservar_reset_inicial=True)
        self.assertIn("antes de enviar", str(e.exception))
        self.assertTrue(e.exception.reintento_visible)
        self.assertEqual(self.credenciales.clave_sol, "solo-sintetica")
        self.assertEqual(max(x.porcentaje for x in self.eventos), 20)
        self.pw.chromium.launch.assert_called_once()
        self.contexto.close.assert_called_once()
        self.credenciales.invalidar()

    def test_no_preserva_si_se_alcanzo_el_formulario(self):
        def reset_despues(*args, **kwargs):
            kwargs["progreso"]("Formulario reconocido; completando credenciales")
            raise RuntimeError("net::ERR_CONNECTION_RESET")
        with patch.object(lab, "conectar_sol", side_effect=reset_despues):
            with self.assertRaises(motor.MotorBuzonError) as e:
                self.ejecutar(conservar_reset_inicial=True)
        self.assertFalse(e.exception.reintento_visible)
        self.assertEqual(self.credenciales.clave_sol, "")

    def test_reset_en_visible_no_permite_otro_intento(self):
        def reset_inicial(*args, **kwargs):
            kwargs["progreso"]("Abriendo menú SOL")
            raise RuntimeError("net::ERR_CONNECTION_RESET")
        with patch.object(lab, "conectar_sol", side_effect=reset_inicial):
            with self.assertRaises(motor.MotorBuzonError) as e:
                self.ejecutar(conservar_reset_inicial=True, visible=True)
        self.assertFalse(e.exception.reintento_visible)
        self.assertEqual(self.credenciales.clave_sol, "")

    def test_segunda_bandeja_incompleta_no_llega_a_cien(self):
        with patch.object(lab, "conectar_sol", side_effect=self.conectar), \
             patch.object(lab, "consultar_pagina", side_effect=[
                pagina(2, 1, 1, 1, [10]), pagina(1, 1, 2, 1, [20]),
             ]):
            with self.assertRaises(motor.MotorBuzonError) as e:
                self.ejecutar()
        self.assertEqual(e.exception.completadas, 4)
        self.assertEqual(max(x.porcentaje for x in self.eventos), 80)
        self.contexto.close.assert_called_once()

    def test_cancelacion_antes_de_navegar(self):
        with self.assertRaises(motor.BuzonCancelado):
            self.ejecutar(cancelado=lambda: True)
        self.pw.chromium.launch.assert_not_called()
        self.assertEqual(self.credenciales.clave_sol, "")

    def test_no_acepta_otra_empresa(self):
        self.credenciales.empresa_id = 8
        with self.assertRaises(motor.MotorBuzonError):
            self.ejecutar()
        self.pw.chromium.launch.assert_not_called()
        self.assertEqual(self.credenciales.clave_sol, "")

    def test_visible_solo_si_se_solicita(self):
        with patch.object(lab, "conectar_sol", side_effect=self.conectar), \
             patch.object(lab, "consultar_pagina", side_effect=[
                 pagina(2, 1, 0, 0, []), pagina(1, 1, 0, 0, []),
             ]):
            self.ejecutar(visible=True, navegador="chrome")
        self.pw.chromium.launch.assert_called_once_with(channel="chrome", headless=False, timeout=30000, chromium_sandbox=True)


@unittest.skipUnless(os.environ.get("SYSCONTABLE_BUZON_E2E") == "1"
                     and importlib.util.find_spec("playwright"), "Prueba opcional con navegador")
class MotorOfflineTests(unittest.TestCase):
    def test_portal_sintetico_con_red_totalmente_interceptada(self):
        from playwright.sync_api import sync_playwright
        from types import SimpleNamespace

        elegidos, enviados, consultas = [], [], []
        login = False
        metodo = False

        def portal(route):
            nonlocal login, metodo
            req = route.request
            url = urlsplit(req.url)
            enviados.append((url.hostname, url.path, req.method))
            if url.hostname == lab.MENU_HOST and url.path == lab.MENU_PATH:
                if req.method == "POST":
                    datos = parse_qs(req.post_data or "")
                    if datos.get("metodo") == ["sin"] and metodo:
                        elegidos.append("sin")
                        login = True
                        metodo = False
                    elif datos.get("ruc") == [RUC]:
                        metodo = True
                if metodo:
                    html = f'''<h1>Método de Autenticación</h1>
                    <form method="POST" action="{lab.MENU_URL}">
                      <button name="metodo" value="con">Continuar con código seguro</button>
                      <button name="metodo" value="sin">Continuar sin código</button>
                    </form>'''
                elif not login:
                    html = f'<script>location.replace("https://{lab.LOGIN_HOST}/login")</script>'
                elif "action=buzon" in url.query:
                    html = f'<iframe src="{URL_VISOR}"></iframe>'
                else:
                    # Menú sin RUC: el motor debe corroborarlo en la petición
                    # propia de la interfaz del visor, no agregarlo él mismo.
                    html = '<p>Bienvenido</p><a>Buzón Electrónico</a>'
            elif url.hostname == lab.LOGIN_HOST and url.path == "/login":
                html = f'''<form method="POST" action="{lab.MENU_URL}">
                <input name="ruc" placeholder="RUC"><input name="usuario" placeholder="Usuario">
                <input name="clave" type="password" placeholder="Contraseña">
                <button type="submit">Iniciar sesión</button></form>'''
            elif url.hostname == lab.BUZON_HOST and url.path == lab.BUZON_ROOT + "visor/master":
                html = f"""<p>Buzón</p><script>
                fetch('listNotiMenPag?tipoMsj=2&page=1', {{headers: {{'X-Ruc': '{RUC}'}}}}).catch(()=>{{}});
                fetch('obtenerDetalleNotiMen?codigo=9').catch(()=>{{}});
                fetch('actualizar', {{method:'POST'}}).catch(()=>{{}});
                </script>"""
            elif url.hostname == lab.BUZON_HOST and url.path == lab.LIST_PATH:
                params = parse_qs(url.query)
                tipo, numero = int(params["tipoMsj"][0]), int(params["page"][0])
                if req.header_value("x-ruc") is None:
                    consultas.append((tipo, numero))
                codigos = ([1, 2] if numero == 1 else [3]) if tipo == 2 else []
                body = {"records": 3 if tipo == 2 else 0, "total": 2 if tipo == 2 else 0,
                        "rows": [{"codMensaje": codigo, "desAsunto": "Prueba ficticia"} for codigo in codigos]}
                return route.fulfill(status=200, content_type="application/json", body=json.dumps(body))
            else:
                return route.abort()
            route.fulfill(status=200, content_type="text/html; charset=utf-8", body=html)

        @contextmanager
        def iniciar():
            with sync_playwright() as pw:
                def launch(**kwargs):
                    # Exclusivo de las pruebas en un equipo sin Edge instalado.
                    executable = os.environ.get("SYSCONTABLE_BUZON_TEST_BROWSER")
                    if executable:
                        kwargs.pop("channel")
                        kwargs["executable_path"] = executable
                    real = pw.chromium.launch(**kwargs)
                    def new_context(**opciones):
                        context = real.new_context(**opciones)
                        context.route("**/*", portal)
                        return context
                    return SimpleNamespace(new_context=new_context, close=real.close)
                yield SimpleNamespace(chromium=SimpleNamespace(launch=launch))

        eventos = []
        with patch.dict(os.environ, {"DEBUG": "", "PWDEBUG": ""}):
            r = motor.consultar_buzon(CredencialesBuzon(7, RUC, "PRUEBA", "sintetica"),
                                      empresa_id=7, ruc=RUC, emitir=eventos.append,
                                      _iniciar_playwright=iniciar)
        self.assertEqual(elegidos, ["sin"])
        self.assertEqual(consultas, [(2, 1), (2, 2), (1, 1)])
        self.assertEqual(len(r.notificaciones.registros), 3)
        self.assertEqual(len(r.mensajes.registros), 0)
        self.assertEqual(eventos[-1].porcentaje, 100)
        self.assertFalse(any("obtenerDetalle" in path or "actualizar" in path for _, path, _ in enviados))


if __name__ == "__main__":
    unittest.main()
