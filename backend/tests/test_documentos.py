from io import BytesIO
import shutil
import subprocess
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from docx import Document
from PIL import Image, ImageDraw, ImageFont
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from backend.simiaccess.documentos import (
    DOCX,
    DocumentError,
    DocumentTooLargeError,
    ExtractorDocumentos,
    OCRNoDisponible,
    UnsupportedDocumentError,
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

    def test_pdf_orden_y_paginas(self):
        resultado = self.extractor.extraer(pdf_con_texto(), "application/pdf")
        self.assertEqual(
            [(bloque["id"], bloque["texto"]) for bloque in resultado["bloques"]],
            [("pagina-1", "Primera pagina"), ("pagina-2", "Segunda pagina")],
        )

    def test_pdf_escaneado_renderiza_antes_de_ocr(self):
        with patch.object(self.extractor, "_ocr", return_value="Taller de huertos") as ocr:
            resultado = self.extractor.extraer(imagen_con_texto("PDF"), "application/pdf")
            self.assertEqual(resultado["bloques"][0]["texto"], "Taller de huertos")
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
        texto = self.extractor.extraer(archivo.getvalue(), DOCX)["bloques"][0]["texto"]
        self.assertEqual(texto, "Convocatoria\nFecha | 15/12/2026\nTrae tu DNI")

    def test_txt_utf8_con_bom(self):
        texto = self.extractor.extraer("Inscripción".encode("utf-8-sig"), "text/plain")["bloques"][0]["texto"]
        self.assertEqual(texto, "Inscripción")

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
