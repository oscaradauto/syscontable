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
        checks = [
            str(constraint.sqltext)
            for constraint in Comprobante.__table__.constraints
            if isinstance(constraint, CheckConstraint)
        ]

        self.assertTrue(
            any("VENTA" in check and "COMPRA" in check for check in checks)
        )
        self.assertTrue(
            any("MANUAL" in check and "XML" in check for check in checks)
        )
        self.assertTrue(
            any(
                "REGISTRADO" in check and "CONCILIADO" in check
                for check in checks
            )
        )

    def test_comprobante_usa_importes_decimales(self):
        self.assertEqual(
            str(Comprobante.__table__.c.importe_total.type),
            "NUMERIC(14, 2)",
        )
        self.assertEqual(
            str(Comprobante.__table__.c.tipo_cambio.type),
            "NUMERIC(14, 6)",
        )


if __name__ == "__main__":
    unittest.main()
