import pickle
import unittest

from desktop.app.services.buzon_preparacion import (
    EtapaBuzon, PreparacionBuzon, ProgresoBuzon, preparar_desde_sire,
)


RESULTADO = {
    "estado": "conectado", "servicio": "sire", "ambiente": "produccion",
    "vigencia_segundos": 3600,
}
RUC = "20123456789"


class PreparacionTests(unittest.TestCase):
    def test_solo_respuesta_sire_exitosa_y_explicita(self):
        for invalido in ({}, dict(RESULTADO, estado="error"),
                         dict(RESULTADO, servicio="gre"),
                         dict(RESULTADO, ambiente="beta"),
                         dict(RESULTADO, vigencia_segundos=0),
                         dict(RESULTADO, vigencia_segundos=True)):
            self.assertIsNone(preparar_desde_sire(invalido, 7, RUC, "usuario", "clave"))
        self.assertIsNone(preparar_desde_sire(RESULTADO, 7, "ruc", "usuario", "clave"))
        self.assertIsNotNone(preparar_desde_sire(RESULTADO, 7, RUC, "usuario", "clave"))

    def test_entrega_unica_sin_client_secret_y_con_repr_reservado(self):
        p = preparar_desde_sire(RESULTADO, 7, RUC, "usuario-prueba", "clave-prueba")
        self.assertNotIn("clave-prueba", repr(p))
        self.assertGreater(p.restante_ms(), 0)
        datos = p.retirar(7, RUC)
        self.assertEqual((datos.empresa_id, datos.ruc, datos.usuario_sol, datos.clave_sol),
                         (7, RUC, "usuario-prueba", "clave-prueba"))
        self.assertFalse(hasattr(datos, "client_secret"))
        self.assertNotIn("clave-prueba", repr(datos))
        self.assertNotIn("usuario-prueba", repr(datos))
        for objeto in (p, datos):
            with self.assertRaises(TypeError):
                pickle.dumps(objeto)
        self.assertEqual(p.restante_ms(), 0)
        with self.assertRaises(ValueError):
            p.retirar(7, RUC)

    def test_empresa_o_ruc_incorrectos_invalidan(self):
        for empresa, ruc in ((8, RUC), (7, "20111111111")):
            p = preparar_desde_sire(RESULTADO, 7, RUC, "usuario", "clave")
            with self.assertRaises(ValueError):
                p.retirar(empresa, ruc)
            self.assertEqual(p.restante_ms(), 0)

    def test_vencimiento_monotonico_limitado_y_vigencia_sire(self):
        for vigencia, limite in ((3600, 900), (30, 30)):
            ahora = [100.0]
            p = PreparacionBuzon(7, RUC, "usuario", "clave", vigencia, reloj=lambda: ahora[0])
            self.assertEqual(p.restante_ms(), limite * 1000)
            ahora[0] += limite
            self.assertEqual(p.restante_ms(), 0)
            with self.assertRaises(ValueError):
                p.retirar(7, RUC)

    def test_invalidacion_explicita(self):
        p = preparar_desde_sire(RESULTADO, 7, RUC, "usuario", "clave")
        p.invalidar()
        p.invalidar()
        with self.assertRaises(ValueError):
            p.retirar(7, RUC)


class ProgresoTests(unittest.TestCase):
    def test_hitos_reales_y_cien_solo_al_terminar(self):
        progreso = ProgresoBuzon()
        self.assertEqual(progreso.porcentaje, 0)
        for i, etapa in enumerate(EtapaBuzon, 1):
            progreso.completar(etapa)
            self.assertEqual(progreso.completadas, i)
            self.assertEqual(progreso.porcentaje, i * 100 // progreso.total)
            self.assertEqual(progreso.terminado, i == progreso.total)

    def test_no_permite_saltar_repetir_o_completar_tras_error(self):
        progreso = ProgresoBuzon()
        with self.assertRaises(ValueError):
            progreso.completar(EtapaBuzon.SESION_SOL_AUTENTICADA)
        progreso.completar(EtapaBuzon.CREDENCIALES_PREPARADAS)
        with self.assertRaises(ValueError):
            progreso.completar(EtapaBuzon.CREDENCIALES_PREPARADAS)
        progreso.fallar()
        with self.assertRaises(ValueError):
            progreso.completar(EtapaBuzon.SESION_SOL_AUTENTICADA)
        self.assertEqual(progreso.porcentaje, 20)
        self.assertFalse(progreso.terminado)


if __name__ == "__main__":
    unittest.main()
