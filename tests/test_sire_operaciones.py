import unittest
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import Mock, patch
import requests
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from backend.app.models.sire_operacion import SireOperacion, SireEvento
from backend.app.core.config import settings
from backend.app.services.sire_operacion_service import (
    SireOperacionService, periodo_no_presentado, utc,
)
from backend.app.services.comprobante_service import ConflictError
from tests.test_sire_archivo import doc, comp, RUC as RUC_PRUEBA

RUC = "20123456789"
PER = "202611"
TICKET = "202603080000084"
ENVIO = "202603080000099"


def periodos(codigo="03", estado="No Presentado"):
    return [{"numEjercicio": "2026", "lisPeriodos": [
        {"perTributario": PER, "codEstado": codigo, "desEstado": estado}]}]


class OperacionesTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite+pysqlite:///:memory:")
        self.addCleanup(self.engine.dispose)
        with self.engine.begin() as c:
            c.execute(text("PRAGMA foreign_keys = ON"))
            c.execute(text("CREATE TABLE empresas (id INTEGER PRIMARY KEY)"))
            c.execute(text("INSERT INTO empresas VALUES (7), (8)"))
        SireOperacion.__table__.create(self.engine)
        SireEvento.__table__.create(self.engine)
        self.db = Session(self.engine)
        self.addCleanup(self.db.close)
        self.service = SireOperacionService(self.db)
        self.service._obtener_empresa_activa = Mock(side_effect=lambda i: SimpleNamespace(id=i, ruc=RUC, activo=True))
        self.service.consultar_periodos_sire = Mock(return_value=periodos())
        self.service.solicitar = Mock(return_value={"ticket": TICKET, "listo": False})
        self.comp = {"total_sunat": 1, "total_local": 0, "filas": [{"estado": "SOLO_SUNAT"}]}
        self.service.consultar = Mock(return_value={"listo": True, "comparacion": self.comp})
        self.service.oauth = Mock()
        self.service.oauth.obtener_token.return_value = SimpleNamespace(access_token="mock-token")
        self.habilitar = patch.object(settings, "SIRE_ENVIO_HABILITADO", False)
        self.habilitar.start()
        self.addCleanup(self.habilitar.stop)

    @patch("requests.Session.request")
    def test_aceptacion_real_bloqueada_en_transporte(self, request):
        from backend.app.services.sire_operacion_service import _solicitar_aceptacion
        from backend.app.services.sunat_api_service import SunatApiError
        with self.assertRaises(SunatApiError) as ctx:
            _solicitar_aceptacion("https://api-sire.sunat.gob.pe")
        self.assertEqual(ctx.exception.status_code, 403)
        request.assert_not_called()

    def _solo_transporte_simulado(self):
        # Solo para ensayar el transporte histórico con requests/TUS simulados.
        # Ninguna configuración real puede levantar el bloqueo de esta rama.
        simulacion = patch("backend.app.services.sire_operacion_service.enviar_habilitado", return_value=True)
        simulacion.start()
        self.addCleanup(simulacion.stop)

    def preparar_listo(self, libro="rvie"):
        op = self.service.preparar(7, libro, PER, "ACEPTAR")
        self.assertEqual(op["estado"], "REVISION_PENDIENTE")
        return self.service.revisar(7, libro, PER, op["id"])

    def confirmar(self, op):
        return self.service.ejecutar(7, op["libro"], PER, op["id"], op["confirmacion"], op["huella"])

    @patch("backend.app.services.sire_operacion_service._solicitar_aceptacion")
    def test_preparar_revisar_y_bloqueo_por_defecto(self, post):
        op = self.preparar_listo()
        self.assertEqual(op["estado"], "LISTO")
        self.assertFalse(op["envio_habilitado"])
        with self.assertRaises(ConflictError):
            self.confirmar(op)
        post.assert_not_called()
        events = self.service.eventos(7, "rvie", PER, op["id"])
        self.assertEqual([e["estado"] for e in events], ["PREPARANDO", "REVISION_PENDIENTE", "LISTO"])
        self.assertEqual(len(self.service.listar(7, "rvie", PER)), 1)
        with self.assertRaises(LookupError):
            self.service.eventos(8, "rvie", PER, op["id"])

    @patch("backend.app.services.sire_operacion_service._solicitar_aceptacion")
    def test_acepta_rvie_una_vez_y_seguimiento(self, post):
        self._solo_transporte_simulado()
        settings.SIRE_ENVIO_HABILITADO = True
        op = self.preparar_listo()
        post.return_value.status_code = 200
        post.return_value.json.return_value = {"numTicket": ENVIO}
        sent = self.confirmar(op)
        self.assertEqual(sent["ticket_operacion"], ENVIO)
        self.assertTrue(post.call_args.args[0].endswith(f"/rvie/propuesta/web/propuesta/{PER}/aceptapropuesta"))
        self.assertEqual(sent["estado"], "TICKET_RECIBIDO")
        with self.assertRaises(ConflictError):
            self.confirmar(op)
        with self.assertRaises(ConflictError):
            self.service.preparar(7, "rvie", PER, "ACEPTAR")
        post.assert_called_once()
        self.service._request_json = Mock(return_value={"registros": [
            {"numTicket": ENVIO, "perTributario": PER, "codProceso": "10", "codEstadoProceso": "06"}]})
        self.assertEqual(self.service.seguimiento(7, "rvie", PER, op["id"])["estado"], "TICKET_RECIBIDO")
        self.service._request_json.return_value["registros"][0]["codProceso"] = "2"
        self.assertEqual(self.service.seguimiento(7, "rvie", PER, op["id"])["estado"], "TERMINADO_VERIFICAR")

    @patch("backend.app.services.sire_operacion_service._solicitar_aceptacion")
    def test_rce_resultado_incierto_y_sin_reintentos(self, post):
        self._solo_transporte_simulado()
        settings.SIRE_ENVIO_HABILITADO = True
        op = self.preparar_listo("rce")
        post.side_effect = requests.Timeout()
        result = self.confirmar(op)
        self.assertEqual(result["estado"], "RESULTADO_INCIERTO")
        self.assertTrue(post.call_args.args[0].endswith(f"/rce/propuesta/web/registroslibros/{PER}/aceptarpropuesta"))
        with self.assertRaises(ConflictError):
            self.confirmar(op)
        with self.assertRaises(ConflictError):
            self.service.preparar(7, "rce", PER, "ACEPTAR")
        post.assert_called_once()

    @patch("backend.app.services.sire_operacion_service._solicitar_aceptacion")
    def test_validacion_de_estado_huella_y_vencimiento(self, post):
        self._solo_transporte_simulado()
        settings.SIRE_ENVIO_HABILITADO = True
        op = self.preparar_listo()
        with self.assertRaises(ValueError):
            self.service.ejecutar(7, "rvie", PER, op["id"], "ACEPTAR", op["huella"])
        self.service.consultar_periodos_sire.return_value = periodos("01", "Presentado")
        with self.assertRaises(ConflictError):
            self.confirmar(op)
        self.service.consultar_periodos_sire.return_value = periodos()
        self.comp["total_local"] = 1
        with self.assertRaises(ConflictError):
            self.confirmar(op)
        row = self.db.get(SireOperacion, op["id"])
        row.fecha_creacion = utc() - timedelta(minutes=30)
        self.db.commit()
        with self.assertRaises(ConflictError):
            self.confirmar(op)
        post.assert_not_called()

    @patch("backend.app.services.sire_operacion_service._solicitar_aceptacion")
    def test_dos_revisiones_compiten_por_un_solo_envio(self, post):
        self._solo_transporte_simulado()
        settings.SIRE_ENVIO_HABILITADO = True
        first = self.preparar_listo()
        second = self.preparar_listo()
        post.return_value.status_code = 200
        post.return_value.json.return_value = {"numTicket": ENVIO}
        self.confirmar(first)
        with self.assertRaises(ConflictError):
            self.confirmar(second)
        post.assert_called_once()
        # Incluso un estado reescrito por error no permite repetir una reserva.
        self.db.get(SireOperacion, first["id"]).estado = "LISTO"
        self.db.commit()
        with self.assertRaises(ConflictError):
            self.confirmar(first)
        post.assert_called_once()

    def test_sin_movimiento_o_carga_no_habilitada(self):
        self.service.solicitar.return_value = {"listo": True}
        self.assertEqual(self.service.preparar(7, "rvie", PER, "ACEPTAR")["estado"], "SIN_MOVIMIENTO_NO_HABILITADO")
        self.assertEqual(self.service.preparar(7, "rvie", PER, "REEMPLAZAR")["estado"],
                         "SIN_MOVIMIENTO_NO_HABILITADO")
        with self.assertRaises(ValueError):
            self.service.preparar(7, "rvie", PER, "INVALIDA")

    def archivo_listo(self, libro="rvie", accion="COMPLEMENTAR"):
        self.service._obtener_empresa_activa = Mock(side_effect=lambda i: SimpleNamespace(
            id=i, ruc=RUC_PRUEBA, activo=True, razon_social="EMPRESA PRUEBA"))
        self.comp = comp(doc(libro))
        self.service.consultar.return_value = {"listo": True, "comparacion": self.comp}
        op = self.service.preparar(7, libro, PER, accion)
        return self.service.revisar(7, libro, PER, op["id"])

    @patch("backend.app.services.sire_operacion_service.cargar_zip_propuesta")
    def test_archivo_guardado_y_doble_bandera_de_envio(self, carga):
        import base64
        from hashlib import sha256
        op = self.archivo_listo()
        self.assertEqual(op["estado"], "LISTO")
        self.assertEqual(op["archivo"]["cantidad"], 1)
        self.assertFalse(op["envio_habilitado"])
        result = self.service.descargar_archivo(7, "rvie", PER, op["id"])
        self.assertEqual(sha256(base64.b64decode(result["archivo_b64"])).hexdigest(), op["archivo"]["sha256"])
        settings.SIRE_ENVIO_HABILITADO = True
        with patch.object(settings, "SIRE_CARGA_HABILITADA", False), self.assertRaises(ConflictError):
            self.service.ejecutar(7, "rvie", PER, op["id"], op["confirmacion"], op["huella"],
                                  op["archivo"]["sha256"])
        carga.assert_not_called()

    @patch("backend.app.services.sire_operacion_service.cargar_zip_propuesta")
    def test_reemplazo_tus_simulado_y_reporte_del_ticket(self, carga):
        self._solo_transporte_simulado()
        op = self.archivo_listo("rce", "REEMPLAZAR")
        self.assertEqual(op["archivo"]["omitidos_sunat"], 1)
        self.assertIn("LIBRO COMPLETO PVSIRE VALIDADO", op["confirmacion"])
        settings.SIRE_ENVIO_HABILITADO = True
        carga.return_value = ENVIO
        with patch.object(settings, "SIRE_CARGA_HABILITADA", True):
            with self.assertRaises(ValueError):
                self.service.ejecutar(7, "rce", PER, op["id"], op["confirmacion"], op["huella"], "0"*64)
            sent = self.service.ejecutar(7, "rce", PER, op["id"], op["confirmacion"], op["huella"],
                                          op["archivo"]["sha256"])
            self.assertEqual(sent["ticket_operacion"], ENVIO)
            with self.assertRaises(ConflictError):
                self.service.preparar(7, "rce", PER, "ACEPTAR")
        carga.assert_called_once()
        self.service._request_json = Mock(return_value={"registros": [{
            "numTicket":ENVIO, "perTributario": PER, "codProceso":"61", "codEstadoProceso":"06",
            "archivoReporte":[{"nomArchivoReporte":"errores.zip","codTipoArchivoReporte":"1"}]}]})
        self.assertEqual(self.service.seguimiento(7, "rce", PER, op["id"])["reportes"][0]["nombre"], "errores.zip")
        self.service._request_binary = Mock(return_value=b"reporte")
        self.assertEqual(self.service.descargar_reporte(7, "rce", PER, op["id"], 0)["nombre"], "errores.zip")
        self.service._request_binary.assert_called_once()
        with self.assertRaises(ValueError):
            self.service.descargar_reporte(7, "rce", PER, op["id"], 1)

    @patch("backend.app.services.sire_operacion_service.cargar_zip_propuesta")
    def test_sin_zip_si_cambio_el_documento_o_perfil(self, carga):
        op = self.archivo_listo()
        self.comp["filas"][0]["local"][0]["datos_sire"] = None
        with self.assertRaises(ConflictError):
            self.service.descargar_archivo(7, "rvie", PER, op["id"])
        observed = self.service.revisar(7, "rvie", PER, op["id"])
        self.assertEqual(observed["estado"], "ARCHIVO_OBSERVADO")
        self.assertIsNone(observed["archivo"])
        self.assertIn("perfil", observed["errores_archivo"][0].lower().replace("datos sire", "perfil"))
        carga.assert_not_called()

    @patch("backend.app.services.sire_operacion_service.cargar_zip_propuesta")
    def test_tus_incierto_bloquea_otra_accion(self, carga):
        self._solo_transporte_simulado()
        from backend.app.services.sunat_api_service import SunatApiError
        op = self.archivo_listo()
        settings.SIRE_ENVIO_HABILITADO = True
        carga.side_effect = SunatApiError("No se confirmó")
        with patch.object(settings, "SIRE_CARGA_HABILITADA", True):
            result = self.service.ejecutar(7, "rvie", PER, op["id"], op["confirmacion"],
                                            op["huella"], op["archivo"]["sha256"])
            self.assertEqual(result["estado"], "RESULTADO_INCIERTO")
            with self.assertRaises(ConflictError):
                self.service.preparar(7, "rvie", PER, "REEMPLAZAR")
        carga.assert_called_once()

    @patch("backend.app.services.sire_operacion_service.cargar_zip_propuesta")
    @patch("backend.app.services.sire_operacion_service._solicitar_aceptacion")
    def test_rama_bloquea_todas_las_acciones_aun_con_ambas_banderas_true(self, post, carga):
        with patch.object(settings, "SIRE_ENVIO_HABILITADO", True), \
             patch.object(settings, "SIRE_CARGA_HABILITADA", True):
            for libro in ("rvie", "rce"):
                for accion in ("ACEPTAR", "COMPLEMENTAR", "REEMPLAZAR"):
                    with self.subTest(libro=libro, accion=accion):
                        if accion == "ACEPTAR":
                            self.comp = {"total_sunat": 1, "total_local": 0, "filas": []}
                            self.service.consultar.return_value = {"listo": True, "comparacion": self.comp}
                            op = self.preparar_listo(libro)
                        else:
                            op = self.archivo_listo(libro, accion)
                        self.assertEqual(op["estado"], "LISTO")
                        self.assertFalse(op["envio_habilitado"])
                        archivo = op.get("archivo")
                        if archivo:
                            self.service.descargar_archivo(7, libro, PER, op["id"])
                        with self.assertRaisesRegex(ConflictError, "Envíos bloqueados"):
                            self.service.ejecutar(7, libro, PER, op["id"], op["confirmacion"],
                                op["huella"], archivo["sha256"] if archivo else None)
                        row = self.db.get(SireOperacion, op["id"])
                        self.assertEqual(row.estado, "LISTO")
                        self.assertIsNone(row.clave_envio)
                        self.assertIsNone(row.fecha_envio)
        self.service.oauth.obtener_token.assert_not_called()
        post.assert_not_called()
        carga.assert_not_called()

    def test_periodo_exacto_y_no_duplicados(self):
        self.assertTrue(periodo_no_presentado(periodos(), PER))
        self.assertFalse(periodo_no_presentado(periodos() * 2, PER))
        self.assertFalse(periodo_no_presentado(periodos("03", "Presentado"), PER))
        self.assertFalse(periodo_no_presentado(periodos(), "202612"))
