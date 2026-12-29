import unittest

from sqlalchemy import CheckConstraint, ForeignKeyConstraint, UniqueConstraint

from backend.app.models import Base, Comprobante


class ComprobanteModelTests(unittest.TestCase):
    def test_comprobante_registrado_en_metadata(self):
        self.assertIn("comprobantes", Base.metadata.tables)
        self.assertEqual(Comprobante.__tablename__, "comprobantes")

    def test_comprobante_tiene_relacion_con_empresa(self):
        foreign_keys = [
            constraint
            for constraint in Comprobante.__table__.constraints
            if isinstance(constraint, ForeignKeyConstraint)
        ]

        self.assertTrue(
            any(
                foreign_key.target_fullname == "empresas.id"
                for constraint in foreign_keys
                for foreign_key in constraint.elements
            )
        )

    def test_comprobante_evitar_duplicados_por_empresa_y_documento(self):
        unique_constraints = [
            constraint
            for constraint in Comprobante.__table__.constraints
            if isinstance(constraint, UniqueConstraint)
        ]

        self.assertTrue(
            any(
                tuple(column.name for column in constraint.columns)
                == (
                    "empresa_id",
                    "tipo_operacion",
                    "tipo_comprobante",
                    "serie",
                    "numero",
                )
                for constraint in unique_constraints
            )
        )

    def test_comprobante_limita_operacion_origen_y_estado(self):
        checks = {
            constraint.name: str(constraint.sqltext)
            for constraint in Comprobante.__table__.constraints
            if isinstance(constraint, CheckConstraint)
        }

        self.assertIn("chk_comprobantes_tipo_operacion", checks)
        self.assertIn("VENTA", checks["chk_comprobantes_tipo_operacion"])
        self.assertIn("COMPRA", checks["chk_comprobantes_tipo_operacion"])
        self.assertIn("MANUAL", checks["chk_comprobantes_origen"])
        self.assertIn("XML", checks["chk_comprobantes_origen"])
        self.assertIn("REGISTRADO", checks["chk_comprobantes_estado"])
        self.assertIn("CONCILIADO", checks["chk_comprobantes_estado"])

    def test_comprobante_usa_importes_decimales_con_signo(self):
        for campo in (
            "base_gravada",
            "base_exonerada",
            "base_inafecta",
            "igv",
            "isc",
            "otros_tributos",
            "otros_cargos",
            "importe_total",
        ):
            self.assertEqual(
                str(Comprobante.__table__.c[campo].type),
                "NUMERIC(14, 2)",
            )

        checks = [
            constraint.name
            for constraint in Comprobante.__table__.constraints
            if isinstance(constraint, CheckConstraint)
        ]
        self.assertNotIn("chk_comprobantes_importes_no_negativos", checks)

    def test_comprobante_incluye_referencia_al_documento_modificado(self):
        columnas = Comprobante.__table__.columns
        self.assertIn("tipo_comprobante_modificado", columnas)
        self.assertIn("serie_modificada", columnas)
        self.assertIn("numero_modificado", columnas)
        self.assertIn("fecha_emision_modificada", columnas)

        checks = {
            constraint.name: str(constraint.sqltext)
            for constraint in Comprobante.__table__.constraints
            if isinstance(constraint, CheckConstraint)
        }
        self.assertIn("chk_comprobantes_referencia_completa", checks)

    def test_campos_de_referencia_son_opcionales_individualmente(self):
        for campo in (
            "tipo_comprobante_modificado",
            "serie_modificada",
            "numero_modificado",
            "fecha_emision_modificada",
        ):
            self.assertTrue(Comprobante.__table__.c[campo].nullable)


if __name__ == "__main__":
    unittest.main()
