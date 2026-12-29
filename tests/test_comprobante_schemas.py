import unittest
from datetime import date
from decimal import Decimal

from pydantic import ValidationError

from backend.app.schemas.comprobante import ComprobanteCreate, ComprobanteUpdate


class ComprobanteSchemaTests(unittest.TestCase):
    def datos_validos(self):
        return {
            "tipo_operacion": "venta",
            "tipo_comprobante": "01",
            "serie": "F001",
            "numero": "123",
            "tipo_documento_contraparte": "6",
            "numero_documento_contraparte": "20123456789",
            "razon_social_contraparte": "Proveedor de prueba SAC",
            "fecha_emision": date(2026, 12, 1),
            "base_gravada": Decimal("100.00"),
            "igv": Decimal("18.00"),
            "importe_total": Decimal("118.00"),
        }

    def test_periodo_tributario_opcional_y_valido(self):
        datos = self.datos_validos()
        self.assertIsNone(ComprobanteCreate.model_validate(datos).periodo_tributario)
        self.assertEqual(ComprobanteCreate.model_validate(dict(datos, periodo_tributario="202701")).periodo_tributario, "202701")
        for periodo in ("202611", "202613", "202600", "2026-12"):
            with self.subTest(periodo=periodo), self.assertRaises(ValidationError):
                ComprobanteCreate.model_validate(dict(datos, periodo_tributario=periodo))

    def test_normaliza_tipo_operacion_y_moneda(self):
        datos = self.datos_validos()
        datos["tipo_operacion"] = " venta "
        datos["codigo_moneda"] = "pen"
        comprobante = ComprobanteCreate.model_validate(datos)
        self.assertEqual(comprobante.tipo_operacion, "VENTA")
        self.assertEqual(comprobante.codigo_moneda, "PEN")

    def test_admite_importes_negativos(self):
        datos = self.datos_validos()
        datos.update({
            "tipo_comprobante": "07",
            "tipo_comprobante_modificado": "01",
            "serie_modificada": "F001",
            "numero_modificado": "100",
            "fecha_emision_modificada": date(2026, 11, 1),
            "base_gravada": Decimal("-100.00"),
            "igv": Decimal("-18.00"),
            "importe_total": Decimal("-118.00"),
        })
        comprobante = ComprobanteCreate.model_validate(datos)
        self.assertEqual(comprobante.importe_total, Decimal("-118.00"))

    def test_nota_credito_exige_referencia_completa(self):
        datos = self.datos_validos()
        datos["tipo_comprobante"] = "07"
        with self.assertRaises(ValidationError):
            ComprobanteCreate.model_validate(datos)

    def test_referencia_parcial_no_es_valida(self):
        datos = self.datos_validos()
        datos["tipo_comprobante_modificado"] = "01"
        with self.assertRaises(ValidationError):
            ComprobanteCreate.model_validate(datos)

    def test_moneda_distinta_de_pen_exige_tipo_cambio(self):
        datos = self.datos_validos()
        datos["codigo_moneda"] = "USD"
        with self.assertRaises(ValidationError):
            ComprobanteCreate.model_validate(datos)

    def test_ruc_de_contraparte_debe_tener_once_digitos(self):
        datos = self.datos_validos()
        datos["numero_documento_contraparte"] = "12345"
        with self.assertRaises(ValidationError):
            ComprobanteCreate.model_validate(datos)

    def test_fecha_vencimiento_no_puede_ser_anterior_a_emision(self):
        datos = self.datos_validos()
        datos["fecha_vencimiento"] = date(2026, 11, 30)
        with self.assertRaises(ValidationError):
            ComprobanteCreate.model_validate(datos)

    def test_actualizacion_parcial_permite_un_solo_campo(self):
        cambios = ComprobanteUpdate.model_validate({
            "importe_total": Decimal("-20.00")
        })
        self.assertEqual(cambios.importe_total, Decimal("-20.00"))

    def test_actualizacion_vacia_no_es_valida(self):
        with self.assertRaises(ValidationError):
            ComprobanteUpdate.model_validate({})


if __name__ == "__main__":
    unittest.main()
