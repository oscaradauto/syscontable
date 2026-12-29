import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from desktop.app.services.sire_revision_local import (
    leer_borrador, guardar_borrador, ruta_historial, anotar_historial, leer_historial, verificar_preparacion, exportar_revision_csv,
)

RUC = "20123456789"
PERIODO = "202611"


class RevisionLocalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "borrador.json"
        doc = {"tipo": "01", "serie": "F001", "numero": "1", "contraparte": RUC,
               "fecha_emision": "2026-11-01", "moneda": "PEN", "base": "100", "igv": "18", "total": "118"}
        self.data = {"version": 1, "estado": "BORRADOR_NO_ENVIADO", "empresa_id": 7, "ruc": RUC,
                     "libro": "rce", "periodo": PERIODO, "decision": "COMPLEMENTAR",
                     "fecha_revision_utc": "2026-11-01T12:00:00+00:00",
                     "fuente": "archivo", "criterio_local": "emisión",
                     "comparacion": [{"estado": "SOLO_LOCAL", "sunat": [], "local": [doc], "motivos": []}],
                     "conteos": {"SOLO_LOCAL": 900}}
        self.empresa = {"id": 7, "ruc": RUC, "activo": True}

    def cargar(self, data):
        self.path.write_text(json.dumps(data), encoding="utf-8")
        return leer_borrador(self.path, self.empresa, 7, "rce", PERIODO)

    def test_recalcula_conteos_y_conserva_fecha_original(self):
        result = self.cargar(self.data)
        self.assertEqual(result["comparacion"]["conteos"]["SOLO_LOCAL"], 1)
        self.assertEqual(result["comparacion"]["fecha_comparacion_utc"], self.data["fecha_revision_utc"])
        self.assertEqual(result["decision"], "COMPLEMENTAR")
        pendientes = verificar_preparacion(result["comparacion"], "COMPLEMENTAR", True)
        self.assertTrue(any("TUS" in p for p in pendientes))
        self.assertTrue(any("borrador" in p for p in pendientes))

    def test_rechaza_contexto_o_estado_ajeno(self):
        for campo, valor in (("ruc", "99999999999"), ("empresa_id", 8), ("libro", "rvie"),
                             ("periodo", "202610"), ("estado", "ENVIADO"), ("version", 2)):
            with self.subTest(campo=campo), self.assertRaises(ValueError):
                self.cargar(dict(self.data, **{campo: valor}))
        self.empresa["activo"] = False
        with self.assertRaises(ValueError):
            self.cargar(self.data)

    def test_rechaza_fila_incoherente_y_json_invalido(self):
        self.data["comparacion"][0]["estado"] = "COINCIDE"
        with self.assertRaises(ValueError):
            self.cargar(self.data)
        self.path.write_text("{", encoding="utf-8")
        with self.assertRaises(ValueError):
            leer_borrador(self.path, self.empresa, 7, "rce", PERIODO)

    def test_historial_separado_registra_solo_metadatos(self):
        root = self.tmp.name
        path = ruta_historial(root, 7, "rce", PERIODO)
        self.assertEqual(leer_historial(path), [])
        anotar_historial(path, "Guardar borrador", "Guardado sin envío", "202603080000084", "ACEPTAR")
        anotar_historial(path, "Abrir borrador", "Restaurado", "no-es-ticket")
        eventos = leer_historial(path)
        self.assertEqual(eventos[0]["accion"], "Abrir borrador")
        self.assertIsNone(eventos[0]["ticket"])
        self.assertEqual(eventos[1]["decision"], "ACEPTAR")
        self.assertEqual(leer_historial(ruta_historial(root, 8, "rce", PERIODO)), [])
        self.assertEqual(leer_historial(ruta_historial(root, 7, "rvie", PERIODO)), [])

    def test_exporta_candidato_sin_permitir_carga_y_escapa_formula(self):
        import csv
        result = self.cargar(self.data)["comparacion"]
        result["filas"][0]["local"][0]["razon_social"] = "=1+2"
        path = self.path.with_suffix(".csv")
        self.assertEqual(exportar_revision_csv(path, result, "COMPLEMENTAR"), 1)
        with path.open(encoding="utf-8-sig", newline="") as f:
            row = next(csv.DictReader(f))
        self.assertIn("no habilitado", row["pendiente"])
        self.assertEqual(row["razon_social"], "'=1+2")
        with self.assertRaises(ValueError):
            exportar_revision_csv(path, result, "ACEPTAR")

    def test_guardado_atomico_y_recuperable(self):
        guardar_borrador(self.path, self.data)
        result = leer_borrador(self.path, self.empresa, 7, "rce", PERIODO)
        self.assertEqual(result["decision"], "COMPLEMENTAR")
        original = self.path.read_bytes()
        with self.assertRaises(ValueError):
            guardar_borrador(self.path, {"importe": float("nan")})
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(list(self.path.parent.glob(".sire-*.tmp")), [])
