import unittest
from io import BytesIO
from zipfile import ZipFile
from backend.app.services.sire_archivo import generar_archivo, ArchivoInvalido, nombre_archivo
from backend.app.schemas.comprobante import ComprobanteCreate

# RUC sintéticos con dígito de control correcto. No se consulta SUNAT.
RUC = "20999999990"
PROVEEDOR = "20999999981"
PER = "202611"


def doc(libro="rvie", **cambios):
    perfil = {"forma_emision": "FISICO", "confirmado": True}
    if libro == "rce":
        perfil.update(destino_rce="DGNG", clasificacion_rce="2")
    return dict({"id": 1, "tipo": "01", "serie": "0001", "numero": "12",
                 "tipo_documento": "6", "contraparte": PROVEEDOR, "razon_social": "PRUEBA Ñ",
                 "fecha_emision": "2026-11-15", "periodo_tributario": PER, "estado": "REGISTRADO",
                 "moneda": "PEN", "tipo_cambio": None, "base": "100.00", "igv": "18.00",
                 "base_exonerada": "10.00", "base_inafecta": "2.00", "isc": "0.00",
                 "otros_tributos": "0.00", "otros_cargos": "0.00", "total": "130.00",
                 "datos_sire": perfil}, **cambios)


def comp(*docs, solo_sunat=1):
    return {"total_sunat": solo_sunat, "total_local": len(docs),
            "filas": [{"estado": "SOLO_LOCAL", "local": [d], "sunat": []} for d in docs]
                     + [{"estado": "SOLO_SUNAT", "local": [], "sunat": [{}]} for _ in range(solo_sunat)]}


def generar(comparacion, libro="rvie", accion="COMPLEMENTAR", correlativo=1):
    return generar_archivo(comparacion, RUC, "EMPRESA SINTÉTICA", libro, PER, accion, correlativo)


def campos(paquete):
    with ZipFile(BytesIO(paquete.contenido)) as z:
        assert z.namelist() == [paquete.nombre[:-4]+".txt"]
        raw = z.read(z.namelist()[0])
        assert raw.endswith(b"|\r\n")
    return [linea[:-1].split("|") for linea in raw.decode("utf-8").splitlines()]


class ArchivoTests(unittest.TestCase):
    def test_rvie_complemento_50_campos_y_nombre(self):
        a = generar(comp(doc()), correlativo=7)
        self.assertEqual(a.nombre, f"{RUC}-CPF-{PER}-07.zip")
        row, = campos(a)
        self.assertEqual(len(row), 50)
        self.assertEqual(row[:13], [RUC, "EMPRESA SINTÉTICA", PER, "", "15/11/2026", "",
            "01", "0001", "12", "", "6", PROVEEDOR, "PRUEBA Ñ"])
        self.assertEqual(row[13:27], ["0.00","100.00","0.00","18.00","0.00","10.00","2.00",
            "0.00","0.00","0.00","0.00","0.00","130.00","PEN"])
        self.assertEqual(a.contenido, generar(comp(doc()), correlativo=7).contenido)
        self.assertEqual(a.omitidos_sunat, 0)

    def test_rvie_reemplazo_33_campos(self):
        d = doc(serie="F001", datos_sire={"forma_emision":"ELECTRONICO", "confirmado": True})
        a = generar(comp(d, solo_sunat=2), accion="REEMPLAZAR")
        self.assertEqual(a.nombre, f"LE{RUC}{PER}00140400021112.zip")
        self.assertEqual(len(campos(a)[0]), 33)
        self.assertEqual(a.omitidos_sunat, 2)

    def test_rce_complemento_76_y_reemplazo_37_campos(self):
        for accion, cantidad in (("COMPLEMENTAR", 76), ("REEMPLAZAR", 37)):
            a = generar(comp(doc("rce")), "rce", accion)
            row, = campos(a)
            self.assertEqual(len(row), cantidad)
            self.assertEqual(row[8:14], ["", "12", "", "6", PROVEEDOR, "PRUEBA Ñ"])
            self.assertEqual(row[14:21], ["0.00","0.00","100.00","18.00","0.00","0.00","12.00"])
            self.assertEqual(row[24:26], ["130.00", "PEN"])
            self.assertEqual(row[32], "2")
            self.assertEqual(a.nombre, f"{RUC}-CP-{PER}-01.zip" if accion == "COMPLEMENTAR" else
                             f"LE{RUC}{PER}00080400021112.zip")

    def test_nc_mismo_mes_y_signo(self):
        d = doc(tipo="07", base="-100", igv="-18", base_exonerada="-10",
                base_inafecta="-2", total="-130", tipo_comprobante_modificado="01",
                fecha_emision_modificada="2026-11-01", serie_modificada="0001", numero_modificado="1")
        row, = campos(generar(comp(d)))
        self.assertEqual(row[14], "-100.00")
        self.assertEqual(row[28:32], ["01/11/2026", "01", "0001", "1"])

    def test_bloquea_todo_si_un_candidato_no_es_valido(self):
        for d in (doc(id=2, datos_sire=None), doc(id=2, total="118"),
                  doc(id=2, periodo_tributario=None), doc(id=2, moneda="USD"),
                  doc(id=2, razon_social="TEXTO|EXTRA"), doc(id=2, contraparte="12345678901"),
                  doc(id=2, serie="F001", datos_sire={"forma_emision":"ELECTRONICO", "confirmado":True}),
                  doc(id=2, estado="OBSERVADO"), doc(id=2, fecha_emision="2026-10-15"),
                  doc(id=2, isc="1.00")):
            with self.subTest(d=d), self.assertRaises(ArchivoInvalido) as ctx:
                generar(comp(doc(), d))
            self.assertIn("#2", ctx.exception.errores[0])

    def test_sin_solo_local_no_hay_complemento(self):
        c = comp(doc(), solo_sunat=0)
        c["filas"][0]["estado"] = "COINCIDE"
        with self.assertRaises(ArchivoInvalido):
            generar(c)

    def test_no_permite_ambiguedad_ni_archivo_vacio(self):
        for c in (comp(), {"filas":[{"estado":"REVISAR","local":[doc()],"sunat":[]}]}):
            with self.assertRaises(ArchivoInvalido):
                generar(c, accion="REEMPLAZAR")

    def test_perfil_compra_explicitamente_clasificado(self):
        with self.assertRaises(ArchivoInvalido):
            generar(comp(doc("rce", datos_sire={"forma_emision":"FISICO","confirmado":True})), "rce")


if __name__ == "__main__":
    unittest.main()
