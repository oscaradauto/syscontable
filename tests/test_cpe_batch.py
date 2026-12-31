"""Pruebas de lote CPE sin MySQL ni llamadas reales a SUNAT."""
import csv
import tempfile
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import Mock, patch

from desktop.app.services.cpe_batch import (
    CAMPOS, MAX_DOCUMENTOS, MAX_BYTES, PENDIENTE, cargar_archivo_lote,
    consultar_lote, guardar_plantilla, guardar_resultados, leer_lote,
)
from desktop.app.services.sunat_api_client import SunatApiError

HEADER = ";".join(CAMPOS)
CSV = HEADER + "\n20987654321;1;f001;001;15122026;118,00\n20987654321;03;b001;2;2026-12-15;50.00\n"
ACEPTADO = {"success": True, "data": {"estadoCp": "1", "estadoRuc": "00",
             "condDomiRuc": "00", "Observaciones": ["Receptor diferente"]}}
NO_EXISTE = {"success": True, "data": {"estadoCp": "0"}}


class CpeBatchTests(unittest.TestCase):
    def test_importa_csv_y_excel_pegado_normaliza_datos(self):
        filas = leer_lote("\ufeff" + CSV)
        self.assertEqual(filas[0], {
            "numRuc": "20987654321", "codComp": "01", "numeroSerie": "F001",
            "numero": 1, "fechaEmision": "15/12/2026", "monto": "118.00",
        })
        self.assertEqual(filas[1]["fechaEmision"], "15/12/2026")
        tsv = "\t".join(CAMPOS) + "\n20987654321\t3\tB001\t2\t5/1/2026\t50,00\n"
        self.assertEqual(leer_lote(tsv)[0]["fechaEmision"], "05/01/2026")
        csv_coma = ",".join(f'"{campo}"' for campo in CAMPOS) + '\n20987654321,01,F001,1,15/12/2026,"118,00"\n'
        self.assertEqual(leer_lote(csv_coma)[0], filas[0])

    def test_rechaza_duplicados_campos_invalidos_y_archivo_vacio(self):
        casos = [
            HEADER,
            CSV + "20987654321;01;F001;1;15/12/2026;118.00\n",
            HEADER + "\n20987654321;01;F001;1;31/02/2026;118.00\n",
            HEADER + "\n20987654321;99;F001;1;15/12/2026;118.00\n",
            HEADER + "\n20987654321;01;F001;1;15/12/2026;=SUM(1)\n",
            "ruc;tipo;serie;numero;fecha;total\n",
            HEADER + "\n20987654321;01;F001;1\n",
        ]
        for texto in casos:
            with self.subTest(texto=texto), self.assertRaises(ValueError):
                leer_lote(texto)

    def test_limites_locales(self):
        datos = HEADER + "\n" + "".join(
            f"20987654321;01;F001;{i+1};15/12/2026;1.00\n"
            for i in range(MAX_DOCUMENTOS+1))
        with self.assertRaisesRegex(ValueError, "Máximo"):
            leer_lote(datos)
        with self.assertRaisesRegex(ValueError, "demasiado grande"):
            leer_lote(" " * (MAX_BYTES+1))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "grande.csv"
            path.write_bytes(b"a" * (MAX_BYTES+1))
            with self.assertRaisesRegex(ValueError, "demasiado grande"):
                cargar_archivo_lote(path)

    def test_plantilla_archivo_y_exportacion_no_ejecuta_formulas(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "lote.csv"
            guardar_plantilla(path)
            self.assertEqual(path.read_text(encoding="utf-8-sig").strip(), HEADER)
            path.write_text(CSV, encoding="utf-8-sig")
            filas = cargar_archivo_lote(path)
            resultado = ("Completada", "Aceptado (1)", "Activo (00)", "Habido (00)", "=1+1")
            guardar_resultados(path, filas, [resultado, PENDIENTE])
            with path.open(encoding="utf-8-sig", newline="") as f:
                exportado = list(csv.reader(f, delimiter=";"))
            self.assertEqual(exportado[1][-1], "'=1+1")
            self.assertEqual(exportado[2][6], "Pendiente")

    def test_consulta_resultados_en_orden_y_misma_empresa(self):
        filas = leer_lote(CSV)
        api = Mock()
        api.consultar_validez_cpe.side_effect = [ACEPTADO, NO_EXISTE]
        informar = Mock()
        with patch("desktop.app.services.cpe_batch.PAUSA_SEGUNDOS", 0):
            self.assertEqual(consultar_lote(api, 7, list(enumerate(filas)), Event(), informar),
                             "completado")
        self.assertEqual([c.args for c in api.consultar_validez_cpe.call_args_list],
                         [(7, filas[0]), (7, filas[1])])
        self.assertEqual(informar.call_args_list[0].args[1][1], "Aceptado (1)")
        self.assertEqual(informar.call_args_list[0].args[1][-1], "Receptor diferente")
        self.assertEqual(informar.call_args_list[1].args[1][1], "No existe (0)")

    def test_business_error_no_se_confunde_con_comprobante_inexistente(self):
        filas = leer_lote(CSV)
        api = Mock()
        api.consultar_validez_cpe.side_effect = [
            {"success": False, "message": "Consulta rechazada", "errorCode": "123"},
            ACEPTADO,
        ]
        informar = Mock()
        with patch("desktop.app.services.cpe_batch.PAUSA_SEGUNDOS", 0):
            self.assertEqual(consultar_lote(api, 7, list(enumerate(filas)), Event(), informar),
                             "completado")
        self.assertEqual(informar.call_args_list[0].args[1][0], "No completada")
        self.assertEqual(informar.call_args_list[0].args[1][1], "")
        self.assertIn("123", informar.call_args_list[0].args[1][-1])
        self.assertEqual(api.consultar_validez_cpe.call_count, 2)

    def test_error_tecnico_detiene_sin_reintentar_ni_consultar_pendientes(self):
        filas = leer_lote(CSV)
        api = Mock()
        api.consultar_validez_cpe.side_effect = SunatApiError("HTTP 429")
        informar = Mock()
        self.assertEqual(consultar_lote(api, 7, list(enumerate(filas)), Event(), informar), "error")
        api.consultar_validez_cpe.assert_called_once_with(7, filas[0])
        informar.assert_called_once_with(0, ("Error de consulta", "", "", "", "HTTP 429"))

    def test_cancelacion_conserva_resultado_en_curso(self):
        filas = leer_lote(CSV)
        api = Mock()
        api.consultar_validez_cpe.return_value = ACEPTADO
        cancelar = Event()
        informar = Mock(side_effect=lambda *_: cancelar.set())
        self.assertEqual(consultar_lote(api, 7, list(enumerate(filas)), cancelar, informar),
                         "cancelado")
        api.consultar_validez_cpe.assert_called_once_with(7, filas[0])
        self.assertEqual(informar.call_count, 1)


if __name__ == "__main__":
    unittest.main()
