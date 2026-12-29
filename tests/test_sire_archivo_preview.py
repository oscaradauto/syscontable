import os
import unittest
from base64 import b64encode
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication

from desktop.app.services.sire_archivo_local import inspeccionar_archivo, guardar_archivo_exacto
from desktop.app.views.sire_archivo_preview import SireArchivoPreview
from tests.test_sire_archivo import comp, doc, generar, RUC, PROVEEDOR, PER


def respuesta(archivo):
    return dict(archivo.resumen(), archivo_b64=b64encode(archivo.contenido).decode("ascii"))


class ArchivoPreviewTests(unittest.TestCase):
    def test_bytes_de_referencia_por_anexo(self):
        # Referencias sintéticas escritas por posiciones conocidas; no derivadas
        # del generador. Detectan desplazamientos, campos libres y terminadores.
        inicio = [RUC, "EMPRESA SINTÉTICA", PER, "", "15/11/2026", "", "01", "0001"]
        rvie = inicio + ["12", "", "6", PROVEEDOR, "PRUEBA Ñ"] + [
            "0.00", "100.00", "0.00", "18.00", "0.00", "10.00", "2.00",
            "0.00", "0.00", "0.00", "0.00", "0.00", "130.00", "PEN",
            "", "", "", "", "", ""]
        rce = inicio + ["", "12", "", "6", PROVEEDOR, "PRUEBA Ñ"] + [
            "0.00", "0.00", "100.00", "18.00", "0.00", "0.00", "12.00",
            "0.00", "0.00", "0.00", "130.00", "PEN",
            "", "", "", "", "", "", "2", "", "", "0.00", ""]
        self.assertEqual((len(rvie), len(rce)), (33, 37))
        for libro, ref, complemento in (("rvie", rvie, 50), ("rce", rce, 76)):
            for accion in ("COMPLEMENTAR", "REEMPLAZAR"):
                with self.subTest(libro=libro, accion=accion):
                    a = generar(comp(doc(libro)), libro, accion)
                    campos = ref + [""]*(complemento-len(ref)) if accion == "COMPLEMENTAR" else ref
                    esperado = ("|".join(campos) + "|\r\n").encode("utf-8")
                    v = inspeccionar_archivo(respuesta(a), a.resumen())
                    self.assertEqual(v.txt_bytes, esperado)
                    self.assertEqual(v.zip_bytes, a.contenido)
                    self.assertEqual(v.nombre_txt, a.nombre[:-4]+".txt")
                    self.assertEqual(v.lineas, (esperado.decode()[:-2],))

    def test_bloquea_manifiesto_distinto_archivo_alterado_y_zip_inseguro(self):
        a = generar(comp(doc()))
        r = respuesta(a)
        for cambio in ({"nombre":"otro.zip"}, {"cantidad":2}, {"campos":49}, {"archivo_b64":"!!!!"},
                       {"archivo_b64":b64encode(a.contenido+b"x").decode()}):
            with self.subTest(cambio=cambio), self.assertRaises(ValueError):
                inspeccionar_archivo(dict(r, **cambio), a.resumen())
        for nombre, datos in (("../malicioso.txt", b"a|\r\n"),
                              (a.nombre[:-4]+".txt", b"a|\r\n")):
            buf = BytesIO()
            with ZipFile(buf, "w") as z:
                z.writestr(nombre, datos)
            manifest = dict(a.resumen(), sha256=sha256(buf.getvalue()).hexdigest())
            with self.assertRaises(ValueError):
                inspeccionar_archivo(dict(manifest, archivo_b64=b64encode(buf.getvalue()).decode()), manifest)

    def test_rechaza_importe_o_moneda_invalidos(self):
        a = generar(comp(doc()))
        v = inspeccionar_archivo(respuesta(a), a.resumen())
        for pos, valor in ((25, "NaN"), (25, "100.001"), (26, "USD")):
            campos = v.lineas[0].split("|")
            campos[pos] = valor
            buf = BytesIO()
            with ZipFile(buf, "w") as z:
                z.writestr(v.nombre_txt, ("|".join(campos) + "\r\n").encode("utf-8"))
            manifest = dict(a.resumen(), sha256=sha256(buf.getvalue()).hexdigest())
            with self.assertRaises(ValueError):
                inspeccionar_archivo(dict(manifest, archivo_b64=b64encode(buf.getvalue()).decode()), manifest)

    def test_guardado_de_bytes_y_nombre_exacto(self):
        a = generar(comp(doc()))
        v = inspeccionar_archivo(respuesta(a), a.resumen())
        with TemporaryDirectory() as tmp:
            p = Path(tmp) / v.nombre_txt
            guardar_archivo_exacto(p, v.nombre_txt, v.txt_bytes)
            self.assertEqual(p.read_bytes(), v.txt_bytes)
            with self.assertRaises(ValueError):
                guardar_archivo_exacto(Path(tmp)/"otro.txt", v.nombre_txt, v.txt_bytes)
            self.assertEqual(list(Path(tmp).iterdir()), [p])

    def test_navegacion_preserva_campos_vacios_y_linea(self):
        app = QApplication.instance() or QApplication([])
        a = generar(comp(doc(), doc(id=2, numero="13")))
        v = inspeccionar_archivo(respuesta(a), a.resumen())
        dialog = SireArchivoPreview(v, a.resumen(), True)
        self.addCleanup(dialog.close)
        self.assertEqual(dialog.table.rowCount(), 50)
        self.assertEqual(dialog.table.item(8, 1).text(), "12")
        self.assertEqual(dialog.table.item(9, 1).text(), "")
        self.assertFalse(dialog.anterior.isEnabled())
        dialog.siguiente.click()
        self.assertEqual(dialog.table.item(8, 1).text(), "13")
        self.assertEqual(dialog.linea.toPlainText(), v.lineas[1])
        self.assertFalse(dialog.siguiente.isEnabled())
        app.processEvents()
