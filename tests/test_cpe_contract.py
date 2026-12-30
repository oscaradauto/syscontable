import unittest

from backend.app.core.cpe import (
    CONDICIONES_RUC, ESTADOS_CP, ESTADOS_RUC, etiqueta_estado,
    normalizar_respuesta_cpe, preparar_consulta_cpe,
)


class CpeContractTests(unittest.TestCase):
    def test_normaliza_sin_redondear_y_conserva_centimos(self):
        self.assertEqual(preparar_consulta_cpe(
            " 20123456789 ", "01", "f001", "000123", "15/12/2026", "118,5"),
            {"numRuc": "20123456789", "codComp": "01", "numeroSerie": "F001",
             "numero": 123, "fechaEmision": "15/12/2026", "monto": "118.50"})
        for tipo in ("01", "03", "07", "08"):
            self.assertEqual(preparar_consulta_cpe(
                "20123456789", tipo, "E001", 1, "29/02/2024", "0")["monto"], "0.00")

    def test_rechaza_campos_invalidos(self):
        valid = ["20123456789", "01", "F001", "1", "15/12/2026", "118.00"]
        for index, invalid in (
            (0, "2012345678"), (0, "٢٠١٢٣٤٥٦٧٨٩"), (1, "99"), (2, "F/01"),
            (2, "A001X"), (3, "0"), (3, "100000000"), (3, True), (3, 1.2),
            (4, "31/02/2026"), (4, "2026-12-15"), (5, ""), (5, None),
            (5, "-1"), (5, "NaN"), (5, "Infinity"), (5, "1.005"),
            (5, "1,000.00"), (5, "100000000.00"),
        ):
            with self.subTest(index=index, invalid=invalid), self.assertRaises(ValueError):
                values = valid.copy()
                values[index] = invalid
                preparar_consulta_cpe(*values)

    def test_estados_oficiales_y_observaciones(self):
        for code, label in ESTADOS_CP.items():
            result = normalizar_respuesta_cpe({"success": True, "data": {
                "estadoCp": int(code), "estadoRuc": 0, "condDomiRuc": "12",
                "Observaciones": ["Fecha distinta"], "extra": "no mostrar"}})
            data = result["data"]
            self.assertEqual(data["estadoCp"], code)
            self.assertEqual(etiqueta_estado(ESTADOS_CP, code), f"{label} ({code})")
            self.assertEqual(etiqueta_estado(ESTADOS_RUC, data["estadoRuc"]), "Activo (00)")
            self.assertEqual(etiqueta_estado(CONDICIONES_RUC, data["condDomiRuc"]), "No habido (12)")
            self.assertEqual(data["observaciones"], ["Fecha distinta"])
            self.assertNotIn("extra", data)

    def test_estados_desconocidos_no_son_aceptados(self):
        data = normalizar_respuesta_cpe({"success": True, "data": {"estadoCp": "99"}})["data"]
        self.assertEqual(etiqueta_estado(ESTADOS_CP, data["estadoCp"]), "Código no reconocido (99)")
        self.assertEqual(etiqueta_estado(ESTADOS_RUC, data["estadoRuc"]), "No informado")

    def test_estructura_anomala_no_es_consulta_exitosa(self):
        for response in (
            [], {}, {"success": "true"}, {"success": True, "data": {}},
            {"success": True, "data": {"estadoCp": "1", "observaciones": "texto"}},
        ):
            with self.subTest(response=response), self.assertRaises(ValueError):
                normalizar_respuesta_cpe(response)


if __name__ == "__main__":
    unittest.main()
