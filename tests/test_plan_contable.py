import unittest
from desktop.app.services.plan_contable import leer_plan_csv
from tests.fixtures_plan_contable import cuentas_iniciales
from backend.app.core.cuentas_contables import identidad_documento, identidades_elegibles


class PlanContableTests(unittest.TestCase):
    def test_csv_y_jerarquia_inicial(self):
        result = leer_plan_csv(b"codigo;nombre;imputable;activa\n60;Compras;0;1\n601;Mercaderias;1;1\n")
        self.assertEqual([c["codigo"] for c in result], ["60", "601"])
        self.assertFalse(result[0]["imputable"])
        mapa = {c["codigo"]: c for c in cuentas_iniciales()}
        for k in mapa:
            if len(k) > 2:
                self.assertIn(k[:-1], mapa)
                self.assertFalse(mapa[k[:-1]]["imputable"])
        for data in (b"", b"codigo,nombre\n01,X", b"codigo,nombre,imputable,activa\n60,X,si,1",
                     b"codigo,nombre,imputable,activa\n60,X,0,1\n60,Y,1,1"):
            with self.assertRaises(ValueError):
                leer_plan_csv(data)

    def test_identidad_no_depende_car_y_bloquea_duplicados(self):
        d = dict(tipo="01", serie="f001", numero="0001", tipo_documento="06", contraparte="20987654321")
        otro = dict(d, numero="1", serie="F001", car="123", tipo_documento="6")
        self.assertEqual(identidad_documento("rce", d), identidad_documento("rce", otro))
        self.assertEqual(identidades_elegibles("rce", [d, otro]), [None, None])
        self.assertTrue(all(identidades_elegibles("rce", [d, dict(d, contraparte="20111111111")])))
        self.assertEqual(identidades_elegibles("rvie", [d, dict(d, contraparte="20111111111")]), [None, None])
        self.assertEqual(identidades_elegibles("rce", [dict(d, numero_final="2")]), [None])
        self.assertEqual(identidades_elegibles("rce", [dict(d, contraparte="")]), [None])
