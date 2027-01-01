"""Pruebas de lote CPE sin MySQL ni llamadas reales a SUNAT."""
import csv
import tempfile
import unittest
from types import SimpleNamespace
from decimal import Decimal
from pathlib import Path
from threading import Event
from unittest.mock import Mock, patch

from desktop.app.services.cpe_batch import (
    CAMPOS, MAX_DOCUMENTOS, MAX_BYTES, PENDIENTE, cargar_archivo_lote,
    consultar_lote, consultar_lotes, analizar_carga_sire, dividir_lotes, guardar_plantilla, guardar_resultados, leer_lote, lote_desde_sire,
)
from desktop.app.services.sunat_api_client import SunatApiError

HEADER = ";".join(CAMPOS)
CSV = HEADER + "\n20987654321;1;f001;001;15122026;118,00\n20987654321;03;b001;2;2026-12-15;50.00\n"
ACEPTADO = {"success": True, "data": {"estadoCp": "1", "estadoRuc": "00",
             "condDomiRuc": "00", "Observaciones": ["Receptor diferente"]}}
NO_EXISTE = {"success": True, "data": {"estadoCp": "0"}}


class CpeBatchTests(unittest.TestCase):
    def test_carga_sire_distingue_emisor_ventas_y_compras(self):
        doc = dict(tipo="01", serie="F001", numero="00000039", numero_final="",
                   tipo_documento="6", contraparte="20987654321", fecha_emision="2023-12-15",
                   moneda="PEN", total=Decimal("112304.54"))
        c = SimpleNamespace(libro="rvie", ruc="20610190554", documentos=[doc])
        filas, omitidos = lote_desde_sire(c, [0])
        self.assertEqual(omitidos, [])
        self.assertEqual(filas[0]["numRuc"], c.ruc)
        self.assertEqual(filas[0]["numero"], 39)
        self.assertEqual(filas[0]["fechaEmision"], "15/12/2023")
        self.assertEqual(filas[0]["monto"], "112304.54")
        c.libro = "rce"
        self.assertEqual(lote_desde_sire(c, [0])[0][0]["numRuc"], doc["contraparte"])

    def test_carga_sire_no_inventa_importes_ni_omite_en_silencio(self):
        d = dict(tipo="01", serie="F001", numero="1", tipo_documento="6",
                 contraparte="20987654321", fecha_emision="2023-12-15", moneda="PEN", total="118.00")
        docs = [d, dict(d, numero="2", moneda="USD"), dict(d, numero="3", total="-118.00"),
                dict(d, numero="4", numero_final="5"), dict(d, numero="6", tipo_documento="1")]
        c = SimpleNamespace(libro="rce", ruc="20610190554", documentos=docs)
        filas, omitidos = lote_desde_sire(c, range(len(docs)))
        self.assertEqual(len(filas), 1)
        self.assertEqual([n for n, _ in omitidos], [2, 3, 4, 5])
        c.documentos = [dict(d, numero=str(i+1)) for i in range(MAX_DOCUMENTOS+1)]
        filas, omitidos = lote_desde_sire(c, range(len(c.documentos)))
        self.assertEqual(len(filas), MAX_DOCUMENTOS+1)
        self.assertFalse(omitidos)
        self.assertEqual([len(lote) for lote in dividir_lotes(filas)], [100, 1])

    def test_carga_sire_300_total_286_aptos_y_14_omitidos(self):
        d = dict(tipo="01", serie="F001", tipo_documento="6", contraparte="20987654321",
                 fecha_emision="2026-12-15", moneda="PEN", total="118.00")
        docs = [dict(d, numero=str(i+1)) for i in range(300)]
        for i in range(13):
            docs[i]["moneda"] = "USD"
        docs[299]["total"] = "-118.00"
        c = SimpleNamespace(libro="rce", ruc="20610190554", documentos=docs)
        aptos, omitidos = analizar_carga_sire(c)
        self.assertEqual((len(aptos), len(omitidos)), (286, 14))
        filas, rechazados = lote_desde_sire(c, range(300))
        self.assertEqual(len(rechazados), 14)
        self.assertEqual([len(x) for x in dividir_lotes(filas)], [100, 100, 86])
        api = Mock()
        api.consultar_validez_cpe.return_value = ACEPTADO
        informar, grupo = Mock(), Mock()
        with patch("desktop.app.services.cpe_batch.PAUSA_SEGUNDOS", 0):
            self.assertEqual(consultar_lotes(api, 7, list(enumerate(filas)), Event(), informar, grupo), "completado")
        self.assertEqual(api.consultar_validez_cpe.call_count, 286)
        self.assertEqual([c.args for c in grupo.call_args_list], [(1,3,100),(2,3,100),(3,3,86)])
        self.assertEqual([c.args[0] for c in informar.call_args_list], list(range(286)))

    def test_error_en_segundo_lote_no_ejecuta_lotes_posteriores(self):
        filas = [(i, {"numero": i+1}) for i in range(286)]
        api = Mock()
        api.consultar_validez_cpe.side_effect = [ACEPTADO]*100 + [SunatApiError("HTTP 429")]
        informar, grupo = Mock(), Mock()
        with patch("desktop.app.services.cpe_batch.PAUSA_SEGUNDOS", 0):
            self.assertEqual(consultar_lotes(api, 7, filas, Event(), informar, grupo), "error")
        self.assertEqual(api.consultar_validez_cpe.call_count, 101)
        self.assertEqual([c.args for c in grupo.call_args_list], [(1,3,100),(2,3,100)])
        self.assertEqual(informar.call_args.args[0], 100)

    def test_pausa_en_frontera_no_inicia_otro_lote(self):
        filas = [(i, {"numero": i+1}) for i in range(101)]
        api = Mock()
        api.consultar_validez_cpe.return_value = ACEPTADO
        cancelar, grupo = Event(), Mock()
        def informar(i, _):
            if i == 99:
                cancelar.set()
        with patch("desktop.app.services.cpe_batch.PAUSA_SEGUNDOS", 0):
            self.assertEqual(consultar_lotes(api, 7, filas, cancelar, informar, grupo), "cancelado")
        self.assertEqual(api.consultar_validez_cpe.call_count, 100)
        grupo.assert_called_once_with(1, 2, 100)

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
