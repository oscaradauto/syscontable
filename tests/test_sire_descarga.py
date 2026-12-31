import unittest
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from openpyxl import load_workbook

from desktop.app.services.sire_descarga import (
    preparar_consulta, guardar_excel, guardar_txts, resumen_totales, ENCABEZADOS,
)

RUC = "20123456789"
PERIODO = "202611"
TICKET = "202603080000084"


def txt(libro="rvie", *, ruc=RUC, periodo=PERIODO, numero="000001", total="118.00",
        base="100.00", igv="18.00", moneda="PEN", contraparte="20987654321", tipo="01", nombre="=1+2"):
    c = [""] * (34 if libro == "rvie" else 40)
    c[:8] = [ruc, "PRUEBA", periodo, "CAR", "10/11/2026", "", tipo, "F001"]
    if libro == "rvie":
        c[8:13] = [numero, "", "6", contraparte, nombre]
        c[14], c[16], c[25], c[26] = base, igv, total, moneda
    else:
        c[9:14] = [numero, "", "6", contraparte, nombre]
        c[14], c[15], c[24], c[25] = base, igv, total, moneda
    return ("|".join(c) + "|\r\n").encode("utf-8")


def zip_bytes(*entries):
    out = BytesIO()
    with ZipFile(out, "w") as z:
        for name, data in entries:
            z.writestr(name, data)
    return out.getvalue()


class SireDescargaTests(unittest.TestCase):
    def preparar(self, content, libro="rvie", origen="REGISTRO PRESENTADO", **kwargs):
        return preparar_consulta(libro, PERIODO, RUC, origen, TICKET, content, **kwargs)

    def test_cuatro_combinaciones_libro_estado_exportan_xlsx_y_txt(self):
        for libro in ("rvie", "rce"):
            for origen in ("REGISTRO PRESENTADO", "PROPUESTA NO PRESENTADA"):
                with self.subTest(libro=libro, origen=origen), TemporaryDirectory() as temp:
                    data = txt(libro) + txt(libro, numero="000002", tipo="07", base="-100.00", igv="-18.00", total="-118.00")
                    paquete = zip_bytes(("original.txt", data))
                    q = self.preparar(paquete, libro, origen)
                    self.assertEqual(q.paquete, paquete)
                    self.assertEqual(q.archivos[0].contenido, data)
                    self.assertEqual(q.documentos[1]["total"], Decimal("-118"))
                    self.assertEqual(resumen_totales(q)[0][1][3], Decimal("0"))
                    target = Path(temp) / "registro.xlsx"
                    guardar_excel(target, q)
                    wb = load_workbook(target, read_only=True)
                    try:
                        self.assertEqual(wb.sheetnames, ["Resumen", "Comprobantes", "TXT 001"])
                        vals = list(wb["Comprobantes"].values)
                        self.assertEqual(vals[0], ENCABEZADOS)
                        self.assertEqual(vals[1][4], "000001")
                        self.assertEqual(vals[1][12], 118)
                        self.assertTrue(vals[1][13] in (None, ""))
                        self.assertEqual(vals[2][12], -118)
                        self.assertEqual(wb["Comprobantes"]["I2"].data_type, "s")
                        self.assertEqual(wb["Comprobantes"]["I2"].value, "=1+2")
                        self.assertTrue(any(c.value == "=1+2" and c.data_type == "s" for c in wb["TXT 001"][2]))
                    finally:
                        wb.close()
                    dest = guardar_txts(temp, q.archivos)[0]
                    self.assertEqual(dest.read_bytes(), data)
                    with self.assertRaises(ValueError):
                        guardar_txts(temp, q.archivos)

    def test_multiparte_agrupador_y_nombres_seguros(self):
        datos = txt()
        otros = txt(numero="002")
        q = self.preparar(zip_bytes(("parte_001.zip", zip_bytes(("../original.txt", datos))),
                                    ("parte_002.zip", zip_bytes(("C:\\ruta\\original.txt", otros)))))
        self.assertEqual([a.contenido for a in q.archivos], [datos, otros])
        self.assertEqual(len(set(a.nombre for a in q.archivos)), 2)
        self.assertTrue(all('/' not in a.nombre and '\\' not in a.nombre for a in q.archivos))
        self.assertEqual(len(q.documentos), 2)

    def test_formato_desconocido_se_exporta_sin_totales_ni_inventar_campos(self):
        q = self.preparar(zip_bytes(("desconocido.txt", b"cod|=1+2|text\r\n")))
        self.assertIsNone(q.documentos)
        self.assertIn("sin interpretar", q.aviso)
        with TemporaryDirectory() as temp:
            p = Path(temp) / "original.xlsx"
            guardar_excel(p, q)
            wb = load_workbook(p, read_only=True)
            try:
                self.assertEqual(wb.sheetnames, ["Resumen", "TXT 001"])
                self.assertEqual(wb["TXT 001"]["D2"].value, "=1+2")
                self.assertEqual(wb["TXT 001"]["D2"].data_type, "s")
            finally:
                wb.close()

    def test_identidad_ajena_y_archivo_danado_se_bloquean(self):
        for data in (txt(ruc="20111111111"), txt(periodo="202610"), b"PKdafdf", b"x\x00y"):
            with self.subTest(data=data[:30]), self.assertRaises(ValueError):
                self.preparar(data)

    def test_totales_monedas_separadas_duplicados_y_diferencias(self):
        q = self.preparar(txt(total="120") + txt() + txt(numero="99", moneda="USD"))
        groups = dict(resumen_totales(q))
        self.assertEqual(groups["PEN"][3], Decimal("238"))
        self.assertEqual(groups["USD"][3], Decimal("118"))
        self.assertIn("diferencia", " ".join(q.documentos[0]["observaciones"]))
        self.assertIn("repetida", " ".join(q.documentos[1]["observaciones"]))
        self.assertIn("Moneda", " ".join(q.documentos[2]["observaciones"]))

    def test_rce_no_confunde_dos_proveedores_mismo_comprobante(self):
        q = self.preparar(txt("rce") + txt("rce", contraparte="20111111111"), "rce")
        self.assertTrue(all(not any("repetida" in o for o in d["observaciones"]) for d in q.documentos))

    def test_sin_archivo_propuesta_no_inventa_txt(self):
        q = self.preparar(None, origen="PROPUESTA NO PRESENTADA", comparacion={"filas": []})
        self.assertEqual(q.documentos, [])
        self.assertEqual(q.archivos, ())
        self.assertIsNone(q.paquete)
        self.assertIn("No se generó un TXT", q.aviso)

    def test_sin_filas_no_certifica_ausencia_de_operaciones(self):
        q = self.preparar(zip_bytes(("vacio.txt", b"")))
        self.assertIsNone(q.documentos)
        self.assertIn("no se certifica", q.aviso)

    def test_zip_con_solo_pdf_no_inventa_txt(self):
        with self.assertRaises(ValueError):
            self.preparar(zip_bytes(("constancia.pdf", b"PDF")))


if __name__ == "__main__":
    unittest.main()
