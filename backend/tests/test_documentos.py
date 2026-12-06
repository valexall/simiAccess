from io import BytesIO
import shutil
import subprocess
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

from docx import Document
from PIL import Image, ImageDraw, ImageFont
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from backend.simiaccess.contratos import SolicitudExplicacion
from backend.simiaccess.documentos import (
    DOCX,
    DocumentError,
    DocumentTooLargeError,
    ExtractorDocumentos,
    OCRNoDisponible,
    UnsupportedDocumentError,
)

PARRAFOS_REVISION = (
    "Requisitos\n\nPresenta una copia simple del documento de identidad en la oficina.",
    "Plazo\n\nEl trámite termina el 18/12/2026 a las 5:30 p. m. y no habrá prórroga.",
)


def pdf_con_texto():
    pdf = PdfWriter()
    for texto in ("Primera pagina", "Segunda pagina"):
        pagina = pdf.add_blank_page(width=250, height=150)
        font = DictionaryObject(
            {NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
             NameObject("/BaseFont"): NameObject("/Helvetica")}
        )
        pagina[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
        )
        datos = DecodedStreamObject()
        datos.set_data(f"BT /F1 18 Tf 10 100 Td ({texto}) Tj ET".encode("ascii"))
        pagina[NameObject("/Contents")] = datos
    archivo = BytesIO()
    pdf.write(archivo)
    return archivo.getvalue()


def imagen_con_texto(formato):
    imagen = Image.new("RGB", (760, 250), "white")
    ImageDraw.Draw(imagen).text((35, 90), "Taller de huertos", fill="black", font=ImageFont.load_default(44))
    archivo = BytesIO()
    imagen.save(archivo, format=formato)
    return archivo.getvalue()


class DocumentosTests(unittest.TestCase):
    def setUp(self):
        self.extractor = ExtractorDocumentos()

    def test_txt_reflujo_antes_de_bloques_y_aviso_solo_de_guiones(self):
        texto = "La ofi-\ncina recibe\nsolicitudes.\nEl taller empieza."
        resultado = self.extractor.extraer(texto.encode(), "text/plain")
        self.assertEqual(resultado, {"bloques": [{"id": "documento", "etiqueta": "Párrafo 1",
            "texto": "La oficina recibe solicitudes.\nEl taller empieza."}],
            "avisos": ["Se unieron 1 palabras cortadas por saltos de línea."]})
        resultado = self.extractor.extraer(b"Recibe\nsolicitudes.", "text/plain")
        self.assertEqual(resultado["avisos"], [])

    def test_docx_reflujo_por_parrafo_y_celda_sin_cruzar_fronteras(self):
        documento = Document()
        documento.add_paragraph("La ofi-\ncina recibe\nsolicitudes.")
        documento.add_paragraph("Documento sepa-")
        documento.add_paragraph("rado.")
        tabla = documento.add_table(1, 1)
        tabla.cell(0, 0).text = "La bi-\nblioteca abre."
        archivo = BytesIO()
        documento.save(archivo)
        resultado = self.extractor.extraer(archivo.getvalue(), DOCX)
        self.assertEqual([b["texto"] for b in resultado["bloques"]], [
            "La oficina recibe solicitudes.\n\nDocumento sepa-\n\nrado.", "La biblioteca abre."])
        self.assertEqual([b["id"] for b in resultado["bloques"]], ["documento-1", "documento-2"])
        self.assertEqual(resultado["bloques"][1]["etiqueta"], "Tabla 1")
        self.assertEqual(resultado["avisos"], ["Se unieron 2 palabras cortadas por saltos de línea."])

    def test_pdf_reflujo_por_pagina_sin_unir_paginas_ni_cambiar_ids(self):
        lector = Mock(is_encrypted=False)
        lector.pages = [Mock(), Mock()]
        lector.pages[0].extract_text.return_value = "La ofi-\ncina recibe\nsolicitudes.\nOtra bi-"
        lector.pages[1].extract_text.return_value = "blioteca recibe\nsolicitudes."
        with patch("backend.simiaccess.documentos.PdfReader", return_value=lector):
            resultado = self.extractor.extraer(b"%PDF-ficticio", "application/pdf")
        self.assertEqual(resultado, {"bloques": [
            {"id": "pagina-1", "etiqueta": "Página 1", "texto": "La oficina recibe solicitudes.\nOtra bi-"},
            {"id": "pagina-2", "etiqueta": "Página 2", "texto": "blioteca recibe solicitudes."}],
            "avisos": ["Se unieron 1 palabras cortadas por saltos de línea."]})

    def test_ocr_imagen_y_pdf_aplican_reflujo_e_informan(self):
        for formato, tipo in (("PNG", "image/png"), ("PDF", "application/pdf")):
            with self.subTest(formato=formato), patch.object(self.extractor, "_ocr", return_value="La ofi-\ncina recibe\nsolicitudes."):
                resultado = self.extractor.extraer(imagen_con_texto(formato), tipo)
                self.assertEqual(resultado["bloques"][0]["texto"], "La oficina recibe solicitudes.")
                self.assertEqual(resultado["avisos"], ["Se unieron 1 palabras cortadas por saltos de línea."])

    def test_pdf_orden_y_paginas(self):
        resultado = self.extractor.extraer(pdf_con_texto(), "application/pdf")
        self.assertEqual(
            [(bloque["id"], bloque["texto"]) for bloque in resultado["bloques"]],
            [("pagina-1", "Primera pagina"), ("pagina-2", "Segunda pagina")],
        )

    def test_pdf_separa_parrafos_dentro_de_una_pagina_y_mantiene_el_origen(self):
        lector = Mock(is_encrypted=False)
        lector.pages = [Mock(), Mock()]
        lector.pages[0].extract_text.return_value = "Aviso de inscripción."
        lector.pages[1].extract_text.return_value = "\n\n".join(PARRAFOS_REVISION)
        with patch("backend.simiaccess.documentos.PdfReader", return_value=lector):
            resultado = self.extractor.extraer(b"%PDF-ficticio", "application/pdf")
        self.assertEqual(resultado["bloques"], [
            {"id": "pagina-1", "etiqueta": "Página 1", "texto": "Aviso de inscripción."},
            {"id": "pagina-2-1", "etiqueta": "Página 2 · Bloque 1", "texto": PARRAFOS_REVISION[0]},
            {"id": "pagina-2-2", "etiqueta": "Página 2 · Bloque 2", "texto": PARRAFOS_REVISION[1]},
        ])

    def test_pdf_distribuye_el_limite_de_bloques_sin_mezclar_paginas(self):
        lector = Mock(is_encrypted=False)
        lector.pages = [Mock() for _ in range(3)]
        textos = ["\n\n".join(
            f"Página {pagina}, párrafo {i}. Presenta una copia simple en la oficina."
            for i in range(6)
        ) for pagina in range(1, 4)]
        for pagina, texto in zip(lector.pages, textos):
            pagina.extract_text.return_value = texto
        with patch("backend.simiaccess.documentos.PdfReader", return_value=lector):
            resultado = self.extractor.extraer(b"%PDF-ficticio", "application/pdf")
        bloques = resultado["bloques"]
        SolicitudExplicacion(consentimiento=True, bloques=[
            {"id": b["id"], "texto": b["texto"]} for b in bloques
        ])
        self.assertEqual(len(bloques), 10)
        self.assertEqual(resultado["avisos"], ["El documento se agrupó en 10 bloques para poder revisarlo."])
        for pagina, texto in enumerate(textos, 1):
            de_pagina = [b["texto"] for b in bloques if b["id"].startswith(f"pagina-{pagina}-")]
            self.assertEqual("\n\n".join(de_pagina), texto)

    def test_pdf_escaneado_renderiza_antes_de_ocr(self):
        with patch.object(self.extractor, "_ocr", return_value="\n\n".join(PARRAFOS_REVISION)) as ocr:
            resultado = self.extractor.extraer(imagen_con_texto("PDF"), "application/pdf")
            self.assertEqual([bloque["texto"] for bloque in resultado["bloques"]], list(PARRAFOS_REVISION))
            self.assertEqual(resultado["bloques"][1]["etiqueta"], "Página 1 · Bloque 2")
            self.assertGreater(ocr.call_args.args[0].width, 700)

    def test_pdf_con_pagina_vacia_informa_y_conserva_el_orden(self):
        pdf = PdfWriter()
        pdf.add_blank_page(width=500, height=500)
        pdf.add_blank_page(width=500, height=500)
        archivo = BytesIO()
        pdf.write(archivo)
        with patch.object(self.extractor, "_ocr", side_effect=["", "Segunda página"]):
            resultado = self.extractor.extraer(archivo.getvalue(), "application/pdf")
        self.assertEqual(resultado["bloques"][0]["id"], "pagina-2")
        self.assertIn("página 1", resultado["avisos"][0])

    def test_formatos_de_imagen(self):
        for formato, tipo in (("PNG", "image/png"), ("JPEG", "image/jpeg")):
            with self.subTest(formato=formato), patch.object(self.extractor, "_ocr", return_value="Texto"):
                self.assertEqual(self.extractor.extraer(imagen_con_texto(formato), tipo)["bloques"][0]["id"], "imagen")

    def test_imagen_separa_bloques_con_sus_titulos(self):
        for formato, tipo in (("PNG", "image/png"), ("JPEG", "image/jpeg")):
            with self.subTest(formato=formato), patch.object(self.extractor, "_ocr", return_value="\n\n".join(PARRAFOS_REVISION)):
                resultado = self.extractor.extraer(imagen_con_texto(formato), tipo)
                self.assertEqual(resultado["bloques"], [
                    {"id": f"imagen-{i}", "etiqueta": f"Imagen · Bloque {i}", "texto": texto}
                    for i, texto in enumerate(PARRAFOS_REVISION, 1)
                ])

    def test_ocr_sin_saltos_divide_un_texto_largo_en_finales_de_oracion(self):
        oraciones = [
            f"Para el paso {i}, presenta el formulario ante el Sr. Rojas antes del 18/12/2026 a las 17:30."
            for i in range(1, 10)
        ]
        texto = " ".join(oraciones)
        with patch.object(self.extractor, "_ocr", return_value=texto):
            bloques = self.extractor.extraer(imagen_con_texto("PNG"), "image/png")["bloques"]
        self.assertGreater(len(bloques), 1)
        self.assertEqual(" ".join(b["texto"] for b in bloques), texto)
        self.assertTrue(all(any(b["texto"].endswith(o) for o in oraciones) for b in bloques))

    def test_informa_cuando_falta_tesseract(self):
        with patch("backend.simiaccess.documentos.subprocess.run", side_effect=FileNotFoundError):
            with self.assertRaisesRegex(OCRNoDisponible, "Tesseract no está instalado"):
                self.extractor.extraer(imagen_con_texto("PNG"), "image/png")

    def test_informa_cuando_falta_el_idioma_espanol(self):
        fallo_ocr = subprocess.CalledProcessError(1, "tesseract")
        idiomas = subprocess.CompletedProcess("tesseract --list-langs", 0, stdout=b"eng\nosd\n")
        with (
            patch("backend.simiaccess.documentos.shutil.which", return_value=self.extractor.tesseract),
            patch("backend.simiaccess.documentos.subprocess.run", side_effect=[fallo_ocr, idiomas]),
        ):
            with self.assertRaisesRegex(OCRNoDisponible, "español"):
                self.extractor.extraer(imagen_con_texto("PNG"), "image/png")

    def test_docx_lee_parrafos_y_tablas_en_orden(self):
        documento = Document()
        documento.add_paragraph("Convocatoria")
        tabla = documento.add_table(1, 2)
        tabla.cell(0, 0).text, tabla.cell(0, 1).text = "Fecha", "15/12/2026"
        documento.add_paragraph("Trae tu DNI")
        archivo = BytesIO()
        documento.save(archivo)
        bloques = self.extractor.extraer(archivo.getvalue(), DOCX)["bloques"]
        # Ahora cada tabla es revisable por separado; el contenido y el orden
        # siguen siendo exactamente los de la aserción original.
        self.assertEqual("\n".join(bloque["texto"] for bloque in bloques),
                         "Convocatoria\nFecha | 15/12/2026\nTrae tu DNI")
        self.assertEqual([bloque["id"] for bloque in bloques], ["documento-1", "documento-2", "documento-3"])
        self.assertEqual(bloques[1]["etiqueta"], "Tabla 1")

    def test_docx_parrafos_titulos_y_tablas_se_revisan_en_orden(self):
        documento = Document()
        documento.add_paragraph("Requisitos")
        contenido = "Texto que explica los requisitos de inscripción y cómo completar el trámite."
        documento.add_paragraph(contenido)
        for numero in (1, 2):
            tabla = documento.add_table(2, 2)
            tabla.cell(0, 0).text, tabla.cell(0, 1).text = f"Fecha {numero}", "15/12/2026"
            tabla.cell(1, 0).text, tabla.cell(1, 1).text = "Hora", "09:00"
            documento.add_paragraph(f"Después de la tabla {numero}.")
        archivo = BytesIO()
        documento.save(archivo)
        resultado = self.extractor.extraer(archivo.getvalue(), DOCX)
        self.assertEqual([bloque["texto"] for bloque in resultado["bloques"]], [
            "Requisitos\n\n" + contenido,
            "Fecha 1 | 15/12/2026\nHora | 09:00", "Después de la tabla 1.",
            "Fecha 2 | 15/12/2026\nHora | 09:00", "Después de la tabla 2.",
        ])
        self.assertEqual([bloque["etiqueta"] for bloque in resultado["bloques"]][::2],
                         ["Requisitos", "Párrafo 3", "Párrafo 5"])
        self.assertEqual(resultado["avisos"], [])

    def test_docx_muchas_tablas_agrupa_sin_perder_orden(self):
        documento = Document()
        esperados = []
        for numero in range(1, 12):
            documento.add_paragraph(f"Antes de tabla {numero}.")
            tabla = documento.add_table(1, 1)
            tabla.cell(0, 0).text = f"Celda {numero}"
            esperados.extend([f"Antes de tabla {numero}.", f"Celda {numero}"])
        archivo = BytesIO()
        documento.save(archivo)
        resultado = self.extractor.extraer(archivo.getvalue(), DOCX)
        self.assertEqual(len(resultado["bloques"]), 10)
        self.assertEqual("\n\n".join(bloque["texto"] for bloque in resultado["bloques"]), "\n\n".join(esperados))
        self.assertEqual(resultado["avisos"], ["El documento se agrupó en 10 bloques para poder revisarlo."])

    def test_txt_varios_parrafos_se_pueden_revisar_por_separado(self):
        parrafos = [(f"Párrafo {numero}. " + "Información para revisar. " * 4).strip() for numero in range(1, 4)]
        texto = "\n\n".join(parrafos).strip()
        resultado = self.extractor.extraer(texto.encode(), "text/plain")
        self.assertEqual(len(resultado["bloques"]), 3)
        self.assertEqual("\n\n".join(bloque["texto"] for bloque in resultado["bloques"]), texto)
        self.assertEqual(resultado["avisos"], [])

    def test_txt_once_parrafos_y_veinte_mil_caracteres_respeta_contrato(self):
        parrafos = [f"Párrafo {numero}. " + "a" * 1000 + "." for numero in range(1, 12)]
        texto = "\n\n".join(parrafos)
        texto += "b" * (20_000 - len(texto))
        resultado = self.extractor.extraer(texto.encode(), "text/plain")
        bloques = resultado["bloques"]
        self.assertEqual(len(bloques), 10)
        self.assertEqual(len({bloque["id"] for bloque in bloques}), 10)
        self.assertEqual("\n\n".join(bloque["texto"] for bloque in bloques), texto)
        self.assertLessEqual(sum(len(bloque["texto"]) for bloque in bloques), 20_000)
        solicitud = SolicitudExplicacion(consentimiento=True, bloques=[
            {"id": bloque["id"], "texto": bloque["texto"]} for bloque in bloques
        ])
        self.assertEqual(len(solicitud.bloques), 10)
        self.assertEqual(resultado["avisos"], ["El documento se agrupó en 10 bloques para poder revisarlo."])

    def test_docx_un_parrafo_conserva_id_documento(self):
        documento = Document()
        documento.add_paragraph("Inscripción")
        archivo = BytesIO()
        documento.save(archivo)
        bloques = self.extractor.extraer(archivo.getvalue(), DOCX)["bloques"]
        self.assertEqual(len(bloques), 1)
        self.assertEqual(bloques[0]["id"], "documento")
        self.assertEqual(bloques[0]["texto"], "Inscripción")

    def test_txt_utf8_con_bom(self):
        bloques = self.extractor.extraer("Inscripción".encode("utf-8-sig"), "text/plain")["bloques"]
        self.assertEqual(bloques[0]["texto"], "Inscripción")
        self.assertEqual(bloques[0]["id"], "documento")

    def test_rechaza_firmas_y_archivos_danados(self):
        for contenido, tipo in (
            (imagen_con_texto("PNG"), "image/jpeg"), (b"\x82\x80", "text/plain"),
            (b"falso", DOCX), (b"falso", "application/pdf"),
        ):
            with self.subTest(tipo=tipo), self.assertRaises(UnsupportedDocumentError):
                self.extractor.extraer(contenido, tipo)
        with self.assertRaises(DocumentError):
            self.extractor.extraer(b"%PDF-1.7\n", "application/pdf")

    def test_limites_de_texto_paginas_y_zip(self):
        with self.assertRaises(DocumentTooLargeError):
            self.extractor.extraer(b"a" * 20_001, "text/plain")
        pdf = PdfWriter()
        for _ in range(11):
            pdf.add_blank_page(width=100, height=100)
        archivo = BytesIO()
        pdf.write(archivo)
        with self.assertRaises(DocumentTooLargeError):
            self.extractor.extraer(archivo.getvalue(), "application/pdf")
        zip_docx = BytesIO()
        with ZipFile(zip_docx, "w") as paquete:
            paquete.writestr("[Content_Types].xml", b"x")
            paquete.writestr("word/document.xml", b"y")
        with patch("backend.simiaccess.documentos.MAX_DOCX_UNCOMPRESSED", 1):
            with self.assertRaises(DocumentTooLargeError):
                self.extractor.extraer(zip_docx.getvalue(), DOCX)

    def test_ocr_real_si_tesseract_esta_disponible(self):
        if not shutil.which(self.extractor.tesseract):
            self.skipTest("Tesseract no está instalado en este entorno.")
        self.extractor.comprobar_ocr()
        for formato, tipo in (("PNG", "image/png"), ("JPEG", "image/jpeg"), ("PDF", "application/pdf")):
            with self.subTest(formato=formato):
                texto = self.extractor.extraer(imagen_con_texto(formato), tipo)["bloques"][0]["texto"]
                self.assertIn("Taller de huertos", texto)
