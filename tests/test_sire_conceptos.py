"""Concepto proviene exclusivamente de las líneas UBL del comprobante correcto."""
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.sax.saxutils import escape
from zipfile import ZipFile
import unittest

from desktop.app.services.sire_conceptos import (
    leer_comprobante_xml, analizar_xml_archivos, aplicar_conceptos, estado_concepto,
)
from desktop.app.services.sire_descarga import preparar_consulta
from tests.test_sire_conciliacion_service import txt, RUC, PERIODO, TICKET, PROVEEDOR


def xml_cpe(*, emisor=PROVEEDOR, receptor=RUC, numero="1", tipo="01",
            fecha="2026-11-10", descripciones=('Televisor plasma de 42", marca "RCA"',),
            raiz=None, legacy=False):
    nombre = raiz or {"07": "CreditNote", "08": "DebitNote"}.get(tipo, "Invoice")
    linea = {"CreditNote": "CreditNoteLine", "DebitNote": "DebitNoteLine"}.get(nombre, "InvoiceLine")

    def parte(rol, doc):
        if legacy:
            inner = f"<cbc:CustomerAssignedAccountID>{doc}</cbc:CustomerAssignedAccountID><cbc:AdditionalAccountID>6</cbc:AdditionalAccountID>"
        else:
            inner = f'<cac:Party><cac:PartyIdentification><cbc:ID schemeID="6">{doc}</cbc:ID></cac:PartyIdentification></cac:Party>'
        return f"<cac:{rol}>{inner}</cac:{rol}>"

    items = "".join(f"<cac:{linea}><cac:Item><cbc:Description>{escape(v)}</cbc:Description></cac:Item></cac:{linea}>" for v in descripciones)
    return (f'<{nombre} xmlns="urn:oasis:names:specification:ubl:schema:xsd:{nombre}-2" '
            'xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2" '
            'xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2">'
            f'<cbc:ID>F001-{numero}</cbc:ID><cbc:IssueDate>{fecha}</cbc:IssueDate>'
            f'<cbc:InvoiceTypeCode>{tipo}</cbc:InvoiceTypeCode><cbc:Note>NO ES CONCEPTO</cbc:Note>'
            + parte("AccountingSupplierParty", emisor) + parte("AccountingCustomerParty", receptor)
            + items + f'</{nombre}>').encode("utf-8")


def paquete(*archivos):
    out = BytesIO()
    with ZipFile(out, "w") as z:
        for nombre, data in archivos:
            z.writestr(nombre, data)
    return out.getvalue()


class ConceptosSireTests(unittest.TestCase):
    def consulta(self, libro, contenido):
        return preparar_consulta(libro, PERIODO, RUC, "PROPUESTA NO PRESENTADA", TICKET, contenido)

    def test_lee_descripciones_reales_sin_confundir_notas(self):
        concepto = 'Televisor plasma de 42", marca "RCA"'
        clave, receptor, td, descripcion = leer_comprobante_xml(xml_cpe(
            numero="00001", descripciones=(concepto, "INSTALACIÓN & SOPORTE", concepto)))
        self.assertEqual(clave, (PROVEEDOR, "01", "F001", "1", "2026-11-10"))
        self.assertEqual((receptor, td), (RUC, "6"))
        self.assertEqual(descripcion, concepto + " | INSTALACIÓN & SOPORTE")

    def test_asocia_auto_xml_zip_compras_y_ventas(self):
        for libro in ("rce", "rvie"):
            emisor, receptor = (PROVEEDOR, RUC) if libro == "rce" else (RUC, PROVEEDOR)
            contenido = paquete(("propuesta.txt", txt(libro)+txt(libro, numero="2")),
                ("parte.zip", paquete(("doc.xml", xml_cpe(emisor=emisor, receptor=receptor, legacy=True)))))
            q = self.consulta(libro, contenido)
            self.assertEqual(q.documentos[0]["concepto"], 'Televisor plasma de 42", marca "RCA"')
            self.assertEqual(q.documentos[1]["concepto"], "")
            self.assertEqual(q.paquete, contenido)
            self.assertIn("1 conceptos vinculados", q.aviso_xml)

    def test_mismo_numero_de_varios_proveedores_no_se_confunde(self):
        otro = "20111111111"
        q = self.consulta("rce", txt("rce")+txt("rce", doc=otro))
        with TemporaryDirectory() as folder:
            p = Path(folder)/"varios.zip"
            p.write_bytes(paquete(("primera.xml", xml_cpe()),
                ("segunda.xml", xml_cpe(emisor=otro, descripciones=("SERVICIO",))),
                ("ajeno.xml", xml_cpe(emisor="20222222222")),
                ("otro_receptor.xml", xml_cpe(receptor="20333333333")),
                ("fecha_distinta.xml", xml_cpe(fecha="2026-11-11")),
                ("tipo_distinto.xml", xml_cpe(tipo="03"))))
            r = analizar_xml_archivos(q, [p])
        self.assertEqual(r.ajenos, 4)
        self.assertEqual(len(r.conceptos), 2)
        self.assertEqual(q.documentos[0]["concepto"], "")  # no muta antes de aplicar
        aplicar_conceptos(q, r)
        self.assertIn("Televisor", q.documentos[0]["concepto"])
        self.assertEqual(q.documentos[1]["concepto"], "SERVICIO")

    def test_xml_no_sobrescribe_con_conflictos_duplicados_o_identidad_ambigua(self):
        q = self.consulta("rce", txt("rce")+txt("rce", numero="2")+txt("rce", numero="2"))
        with TemporaryDirectory() as folder:
            p = Path(folder)/"varios.zip"
            p.write_bytes(paquete(("1.xml", xml_cpe()), ("repetido.xml", xml_cpe()),
                ("conflicto.xml", xml_cpe(descripciones=("Distinto",))),
                ("ambiguo.xml", xml_cpe(numero="2"))))
            r = analizar_xml_archivos(q, [p])
        self.assertEqual((r.repetidos, r.conflictos, r.ajenos), (1, 1, 1))
        self.assertEqual(r.conceptos, {})
        self.assertTrue(all(not d["concepto"] for d in q.documentos))
        aplicar_conceptos(q, r)
        self.assertEqual(estado_concepto(q.documentos[0]), "CONFLICTO")
        self.assertEqual(estado_concepto(q.documentos[1]), "PENDIENTE")

    def test_notas_y_xml_vacio_invalido_o_con_dtd(self):
        for tipo in ("07", "08"):
            self.assertEqual(leer_comprobante_xml(xml_cpe(tipo=tipo))[0][1], tipo)
        for bad in (b"<XML/>", b"<broken", b'<!DOCTYPE x [<!ENTITY a "secret">]><x>&a;</x>',
                    '<!DOCTYPE x [<!ENTITY a "secret">]><x>&a;</x>'.encode("utf-16")):
            with self.assertRaises(ValueError):
                leer_comprobante_xml(bad)
        q = self.consulta("rce", txt("rce"))
        with TemporaryDirectory() as folder:
            p = Path(folder)/"varios.zip"
            p.write_bytes(paquete(("sin.xml", xml_cpe(descripciones=())), ("invalido.xml", b"<XML/>")))
            r = analizar_xml_archivos(q, [p])
        self.assertEqual((r.sin_descripcion, r.invalidos, r.conceptos), (1, 1, {}))


    def test_distingue_xml_pendiente_de_xml_sin_descripcion(self):
        q = self.consulta("rce", paquete(("propuesta.txt", txt("rce")+txt("rce", numero="2"))))
        self.assertIn("No se encontraron XML de comprobantes", q.aviso_xml)
        self.assertTrue(all(estado_concepto(d) == "PENDIENTE" for d in q.documentos))
        with TemporaryDirectory() as folder:
            p = Path(folder)/"sin.xml"
            p.write_bytes(xml_cpe(descripciones=()))
            aplicar_conceptos(q, analizar_xml_archivos(q, [p]))
            self.assertEqual(estado_concepto(q.documentos[0]), "SIN_DESCRIPCION")
            self.assertEqual(estado_concepto(q.documentos[1]), "PENDIENTE")
            p.write_bytes(xml_cpe(descripciones=("Servicio",)))
            aplicar_conceptos(q, analizar_xml_archivos(q, [p]))
            self.assertEqual(estado_concepto(q.documentos[0]), "VINCULADO")
            self.assertEqual(q.documentos[0]["concepto"], "Servicio")
