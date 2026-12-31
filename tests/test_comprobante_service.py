import unittest
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch, MagicMock

from sqlalchemy.exc import IntegrityError

from backend.app.models.comprobante import Comprobante
from backend.app.schemas.comprobante import ComprobanteCreate
from backend.app.services.comprobante_service import (
    ComprobanteService,
    ConflictError,
)


class ComprobanteServiceTests(unittest.TestCase):
    def setUp(self):
        self.db = MagicMock()
        self.db.get.return_value = SimpleNamespace(activo=True)
        self.repo_patch = patch(
            "backend.app.services.comprobante_service.ComprobanteRepository"
        )
        self.repository_class = self.repo_patch.start()
        self.addCleanup(self.repo_patch.stop)
        self.repository = self.repository_class.return_value
        self.service = ComprobanteService(self.db)
        self.repository.tiene_asiento.return_value = False

    def datos_validos(self):
        return ComprobanteCreate.model_validate({
            "tipo_operacion": "VENTA",
            "tipo_comprobante": "01",
            "serie": "F001",
            "numero": "100",
            "tipo_documento_contraparte": "6",
            "numero_documento_contraparte": "20123456789",
            "razon_social_contraparte": "Cliente de prueba SAC",
            "fecha_emision": date(2026, 12, 1),
            "base_gravada": Decimal("100.00"),
            "igv": Decimal("18.00"),
            "importe_total": Decimal("118.00"),
        })

    def test_registra_comprobante_y_confirma_transaccion(self):
        datos = self.datos_validos()
        resultado = self.service.create(1, datos)
        self.repository.create.assert_called_once()
        self.db.commit.assert_called_once()
        self.assertEqual(resultado.empresa_id, 1)
        self.assertEqual(resultado.estado, "REGISTRADO")

    def test_rechaza_empresa_inactiva(self):
        self.db.get.return_value = SimpleNamespace(activo=False)
        with self.assertRaises(ValueError):
            self.service.create(1, self.datos_validos())
        self.repository.create.assert_not_called()

    def test_convierte_duplicado_en_conflicto_y_revierte(self):
        self.repository.create.side_effect = IntegrityError(
            "INSERT", {}, Exception("duplicate")
        )
        with self.assertRaises(ConflictError):
            self.service.create(1, self.datos_validos())
        self.db.rollback.assert_called_once()

    def test_actualiza_un_comprobante_registrado(self):
        datos = self.datos_validos()
        comprobante = Comprobante(
            empresa_id=1,
            **datos.model_dump(),
            estado="REGISTRADO",
        )
        self.repository.get_by_id.return_value = comprobante

        resultado = self.service.update(
            1, 5, {"importe_total": Decimal("-118.00")}
        )

        self.assertEqual(resultado.importe_total, Decimal("-118.00"))
        self.repository.update.assert_called_once()
        self.db.commit.assert_called_once()

    def test_edicion_contable_invalida_el_perfil_sire(self):
        comprobante = Comprobante(
            empresa_id=1, **self.datos_validos().model_dump(), estado="REGISTRADO"
        )
        self.repository.get_by_id.return_value = comprobante
        perfil = {"forma_emision": "ELECTRONICO", "confirmado": True}
        self.service.update(1, 5, {"datos_sire": perfil})
        self.assertTrue(comprobante.datos_sire["confirmado"])
        self.service.update(1, 5, {"razon_social_contraparte": "CORREGIDO"})
        self.assertIsNone(comprobante.datos_sire)
        self.service.update(1, 5, {"datos_sire": perfil})
        self.service.update(1, 5, {"razon_social_contraparte": "CORREGIDO"})
        self.assertTrue(comprobante.datos_sire["confirmado"])

    def test_no_permite_modificar_comprobante_conciliado(self):
        comprobante = Comprobante(
            empresa_id=1,
            **self.datos_validos().model_dump(),
            estado="CONCILIADO",
        )
        self.repository.get_by_id.return_value = comprobante

        with self.assertRaises(ConflictError):
            self.service.update(1, 5, {"importe_total": Decimal("50.00")})
        self.repository.update.assert_not_called()

    def test_no_permite_eliminar_comprobante_validado(self):
        comprobante = Comprobante(
            empresa_id=1,
            **self.datos_validos().model_dump(),
            estado="VALIDADO",
        )
        self.repository.get_by_id.return_value = comprobante

        with self.assertRaises(ConflictError):
            self.service.delete(1, 5)
        self.repository.delete.assert_not_called()


if __name__ == "__main__":
    unittest.main()
