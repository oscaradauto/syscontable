import csv
import io
import unittest
from datetime import date
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from openpyxl import Workbook

from backend.app.services.comprobante_import_service import (
    ComprobanteImportService,
    ImportFileError,
    ImportConflictError,
)


ENCABEZADOS = [
    "tipo_operacion",
    "tipo_comprobante",
    "serie",
    "numero",
    "tipo_documento_contraparte",
    "numero_documento_contraparte",
    "razon_social_contraparte",
    "fecha_emision",
    "importe_total",
]


def crear_csv(filas):
    salida = io.StringIO()
    escritor = csv.writer(salida)
    escritor.writerow(ENCABEZADOS)
    escritor.writerows(filas)
    return salida.getvalue().encode("utf-8")


class ComprobanteImportServiceTests(unittest.TestCase):
    def setUp(self):
        self.db = MagicMock()
        self.db.get.return_value = SimpleNamespace(activo=True)
        self.service = ComprobanteImportService(self.db)

    def test_importa_periodo_tributario_y_rechaza_mes_invalido(self):
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(ENCABEZADOS + ["periodo_tributario"])
        base = ["COMPRA", "01", "E001", "100", "6", "20123456789", "PROVEEDOR", "29/11/2026", "118.00"]
        writer.writerow(base + ["202612"])
        writer.writerow(base[:3] + ["101"] + base[4:] + ["202613"])
        with patch.object(self.service, "_claves_existentes", return_value=set()):
            result = self.service.previsualizar(1, buffer.getvalue().encode(), "compras.csv")
        self.assertEqual(result["validos"], 1)
        self.assertEqual(result["filas"][0]["datos"]["periodo_tributario"], "202612")
        self.assertNotEqual(result["filas"][1]["estado"], "VALIDO")

    def test_previsualiza_csv_y_detecta_duplicado_dentro_del_archivo(self):
        contenido = crear_csv([
            ["VENTA", "01", "F001", "100", "6", "20123456789", "CLIENTE", "29/12/2026", "118.00"],
            ["VENTA", "01", "F001", "100", "6", "20123456789", "CLIENTE", "29/12/2026", "118.00"],
        ])
        with patch.object(self.service, "_claves_existentes", return_value=set()):
            resultado = self.service.previsualizar(1, contenido, "ventas.csv")

        self.assertEqual(resultado["total_filas"], 2)
        self.assertEqual(resultado["validos"], 1)
        self.assertEqual(resultado["duplicados_archivo"], 1)
        self.assertEqual(resultado["filas"][0]["estado"], "VALIDO")
        self.assertEqual(resultado["filas"][1]["estado"], "DUPLICADO_ARCHIVO")

    def test_compras_mismo_correlativo_proveedores_distintos(self):
        contenido = crear_csv([
            ["COMPRA", "01", "F001", "100", "6", "20123456789", "PROVEEDOR", "29/12/2026", "118.00"],
            ["COMPRA", "01", "F001", "000100", "6", "20987654321", "OTRO", "29/12/2026", "118.00"],
        ])
        with patch.object(self.service, "_claves_existentes", return_value=set()):
            resultado = self.service.previsualizar(1, contenido, "compras.csv")
        self.assertEqual(resultado["validos"], 2)

    def test_detecta_comprobante_que_ya_existe_en_base_de_datos(self):
        contenido = crear_csv([
            ["VENTA", "01", "F001", "100", "6", "20123456789", "CLIENTE", "29/12/2026", "118.00"],
        ])
        clave = ("VENTA", "01", "F001", "100")
        with patch.object(self.service, "_claves_existentes", return_value={clave}):
            resultado = self.service.previsualizar(1, contenido, "ventas.csv")

        self.assertEqual(resultado["validos"], 0)
        self.assertEqual(resultado["duplicados_bd"], 1)
        self.assertEqual(resultado["filas"][0]["estado"], "DUPLICADO_BD")

    def test_marca_fila_con_ruc_invalido_sin_detener_archivo(self):
        contenido = crear_csv([
            ["VENTA", "01", "F001", "100", "6", "123", "CLIENTE", "29/12/2026", "118.00"],
        ])
        with patch.object(self.service, "_claves_existentes", return_value=set()):
            resultado = self.service.previsualizar(1, contenido, "ventas.csv")

        self.assertEqual(resultado["errores"], 1)
        self.assertEqual(resultado["filas"][0]["estado"], "ERROR")

    def test_lee_archivo_excel_xlsx(self):
        libro = Workbook()
        hoja = libro.active
        hoja.append(ENCABEZADOS)
        hoja.append([
            "VENTA", "1", "F001", "100", "6", "20123456789",
            "CLIENTE", date(2026, 12, 29), 118,
        ])
        buffer = io.BytesIO()
        libro.save(buffer)

        with patch.object(self.service, "_claves_existentes", return_value=set()):
            resultado = self.service.previsualizar(1, buffer.getvalue(), "ventas.xlsx")

        self.assertEqual(resultado["formato"], "XLSX")
        self.assertEqual(resultado["validos"], 1, resultado["filas"])
        self.assertEqual(resultado["filas"][0]["datos"]["tipo_comprobante"], "01")
        self.assertEqual(resultado["filas"][0]["datos"]["origen"], "EXCEL")

    def test_acepta_campos_opcionales_vacios_y_asume_moneda_pen(self):
        contenido = crear_csv([
            ["VENTA", "01", "F001", "100", "", "20123456789", "CLIENTE", "29/12/2026", "118.00"],
        ])
        with patch.object(self.service, "_claves_existentes", return_value=set()):
            resultado = self.service.previsualizar(1, contenido, "ventas.csv")

        self.assertEqual(resultado["validos"], 1)
        self.assertEqual(resultado["filas"][0]["datos"]["tipo_documento_contraparte"], None)
        self.assertEqual(resultado["filas"][0]["datos"]["codigo_moneda"], "PEN")

    def test_normaliza_claves_existentes_para_comparacion(self):
        from backend.app.core.identidad_comprobante import clave_comprobante, huella_clave
        self.db.execute.return_value.all.return_value = [
            (huella_clave(clave_comprobante("VENTA", "01", "f001", "000100", "")),),
        ]
        claves = self.service._claves_existentes(
            1,
            {("VENTA", "01", "F001", "100")},
        )
        self.assertEqual(claves, {("VENTA", "01", "F001", "100")})

    def test_confirma_solo_filas_autorizadas(self):
        contenido = crear_csv([
            ["VENTA", "01", "F001", "100", "6", "20123456789", "CLIENTE", "29/12/2026", "118.00"],
            ["COMPRA", "01", "E001", "101", "6", "20123456789", "PROVEEDOR", "29/12/2026", "118.00"],
        ])
        with patch.object(self.service, "_claves_existentes", return_value=set()):
            resultado = self.service.confirmar(1, contenido, "lote.csv", [3])
        self.assertEqual(resultado["filas_importadas"], [3])
        self.assertEqual(resultado["importados"], 1)
        self.db.add.assert_called_once()
        guardado = self.db.add.call_args.args[0]
        self.assertEqual(guardado.numero, "101")
        self.assertEqual(guardado.tipo_operacion, "COMPRA")
        self.db.commit.assert_called_once()

    def test_conflicto_si_fila_autorizada_dejo_de_ser_valida(self):
        contenido = crear_csv([
            ["VENTA", "01", "F001", "100", "6", "20123456789", "CLIENTE", "29/12/2026", "118.00"],
            ["VENTA", "01", "F001", "101", "6", "20123456789", "CLIENTE", "29/12/2026", "118.00"],
        ])
        with patch.object(self.service, "_claves_existentes", return_value={("VENTA", "01", "F001", "101")}):
            with self.assertRaises(ImportConflictError):
                self.service.confirmar(1, contenido, "lote.csv", [2, 3])
        self.db.add.assert_not_called()
        self.db.commit.assert_not_called()

    def test_rechaza_selecciones_vacias_repetidas_o_invalidas(self):
        contenido = crear_csv([
            ["VENTA", "01", "F001", "100", "6", "20123456789", "CLIENTE", "29/12/2026", "118.00"],
        ])
        with patch.object(self.service, "_claves_existentes", return_value=set()):
            for seleccion in ([], [2, 2], [True], ["2"], [1], "2"):
                with self.subTest(seleccion=seleccion):
                    with self.assertRaises(ImportFileError):
                        self.service.confirmar(1, contenido, "lote.csv", seleccion)
        self.db.add.assert_not_called()

    def test_rechaza_archivo_con_columnas_obligatorias_ausentes(self):
        contenido = b"serie,numero\nF001,100\n"
        with self.assertRaises(ImportFileError):
            self.service._leer_filas(contenido, "ventas.csv")

    def test_rechaza_extension_no_permitida(self):
        with self.assertRaises(ImportFileError):
            self.service._leer_filas(b"contenido", "ventas.xls")


if __name__ == "__main__":
    unittest.main()
