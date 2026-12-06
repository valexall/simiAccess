"""Extrae bloques de documentos en la máquina que ejecuta la API."""

from io import BytesIO
import math
import os
import shutil
import subprocess
from time import monotonic
from zipfile import ZipFile, is_zipfile

from docx import Document
from docx.table import Table
from PIL import Image, ImageOps, UnidentifiedImageError
from pypdf import PdfReader

from .segmentacion import (
    MAX_BLOQUES_REVISION, Fragmento, agrupar_fragmentos, contar_guiones_ocr,
    reflujo, segmentar_parrafos, segmentar_texto_extraido,
)

MAX_DOCUMENT_BYTES = 10 * 1024 * 1024
MAX_DOCUMENT_PAGES = 10
MAX_IMAGE_PIXELS = 16_000_000
MAX_EXTRACTED_CHARACTERS = 20_000
MAX_DOCX_UNCOMPRESSED = 40 * 1024 * 1024
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
FORMATOS = frozenset(("application/pdf", "image/jpeg", "image/png", DOCX, "text/plain"))
TESSERACT_FALTANTE = "Tesseract no está instalado o no está en el PATH. Configura SIMIACCESS_TESSERACT si ya lo instalaste."


class DocumentError(ValueError):
    """El documento no se puede procesar."""


class DocumentTooLargeError(DocumentError):
    """El documento excede un límite de tamaño."""


class UnsupportedDocumentError(DocumentError):
    """El formato o la firma del documento no coinciden."""


class OCRNoDisponible(RuntimeError):
    """El servicio de reconocimiento no está disponible."""


class ExtractorDocumentos:
    def __init__(self):
        self.tesseract = os.getenv("SIMIACCESS_TESSERACT", "").strip() or "tesseract"

    def comprobar_ocr(self):
        if not shutil.which(self.tesseract):
            raise OCRNoDisponible(TESSERACT_FALTANTE)
        try:
            idiomas = subprocess.run(
                [self.tesseract, "--list-langs"], capture_output=True, check=True, timeout=10
            ).stdout.splitlines()
        except (OSError, subprocess.SubprocessError) as error:
            raise OCRNoDisponible("No se pudo iniciar Tesseract.") from error
        if b"spa" not in {linea.strip() for linea in idiomas}:
            raise OCRNoDisponible("Faltan los datos de Tesseract para español (spa).")

    def extraer(self, contenido: bytes, tipo: str) -> dict:
        if not contenido:
            raise DocumentError("El archivo está vacío.")
        if len(contenido) > MAX_DOCUMENT_BYTES:
            raise DocumentTooLargeError("El archivo supera el límite de 10 MiB.")

        avisos = []
        if tipo == "application/pdf":
            if not contenido.startswith(b"%PDF-"):
                raise UnsupportedDocumentError("El archivo no es un PDF válido.")
            bloques, avisos, agrupados = self._extraer_pdf(contenido)
        elif tipo in ("image/jpeg", "image/png"):
            original = self._extraer_imagen(contenido, tipo)
            texto, _ = reflujo(original)
            self._comprobar_longitud(len(texto.strip()))
            recompuestas = contar_guiones_ocr(original)
            self._avisar_guiones(avisos, recompuestas)
            bloques, agrupados = agrupar_fragmentos(
                segmentar_texto_extraido(texto), prefijo="imagen", etiqueta_origen="Imagen",
            )
        elif tipo == DOCX:
            bloques, agrupados = agrupar_fragmentos(self._extraer_docx(contenido, avisos))
        elif tipo == "text/plain":
            original = self._extraer_txt(contenido)
            texto, _ = reflujo(original)
            recompuestas = contar_guiones_ocr(original)
            self._avisar_guiones(avisos, recompuestas)
            bloques, agrupados = agrupar_fragmentos(segmentar_parrafos(texto))
        else:
            raise UnsupportedDocumentError("Usa PDF, JPG, PNG, DOCX o TXT.")

        if agrupados:
            avisos.append(f"El documento se agrupó en {len(bloques)} bloques para poder revisarlo.")
        if not bloques:
            raise DocumentError("No se encontró texto legible. Prueba con una imagen más nítida.")
        self._comprobar_longitud(sum(len(bloque["texto"]) for bloque in bloques))
        return {"bloques": bloques, "avisos": avisos}

    @staticmethod
    def _avisar_guiones(avisos, cantidad):
        if cantidad:
            avisos.append(f"Se unieron {cantidad} palabras cortadas por saltos de línea.")

    @staticmethod
    def _comprobar_longitud(longitud):
        if longitud > MAX_EXTRACTED_CHARACTERS:
            raise DocumentTooLargeError("El texto extraído supera los 20 000 caracteres.")

    def _extraer_pdf(self, contenido):
        render = None
        try:
            lector = PdfReader(BytesIO(contenido), strict=False)
            if lector.is_encrypted:
                raise DocumentError("El PDF está protegido. Sube una copia sin contraseña.")
            if len(lector.pages) > MAX_DOCUMENT_PAGES:
                raise DocumentTooLargeError("El PDF supera el límite de 10 páginas.")
            paginas, avisos = [], []
            caracteres = 0
            recompuestas = 0
            fin_ocr = monotonic() + 55
            for indice, pagina in enumerate(lector.pages):
                texto = (pagina.extract_text() or "").strip()
                if not texto:
                    if render is None:
                        import pypdfium2

                        render = pypdfium2.PdfDocument(contenido)
                    with self._renderizar_pagina(render, indice) as imagen:
                        texto = self._ocr(imagen, fin_ocr).strip()
                if not texto:
                    avisos.append(f"No se reconoció texto en la página {indice + 1}.")
                    continue
                recompuestas += contar_guiones_ocr(texto)
                texto, _ = reflujo(texto)
                caracteres += len(texto)
                self._comprobar_longitud(caracteres)
                paginas.append((indice + 1, texto))
            self._avisar_guiones(avisos, recompuestas)
            bloques, agrupados = self._bloques_por_pagina(paginas)
            return bloques, avisos, agrupados
        except (DocumentError, OCRNoDisponible):
            raise
        except Exception as error:
            raise DocumentError("No se pudo leer el PDF. Comprueba que se abra correctamente.") from error
        finally:
            if render is not None:
                render.close()

    @staticmethod
    def _bloques_por_pagina(paginas):
        fragmentos = [segmentar_texto_extraido(texto) for _, texto in paginas]
        cupos = [1] * len(paginas)
        # Cada página legible conserva un bloque. Los cupos restantes van a
        # las páginas con más texto por bloque que aún se puedan subdividir.
        for _ in range(MAX_BLOQUES_REVISION - len(paginas)):
            candidatos = (i for i, partes in enumerate(fragmentos) if len(partes) > cupos[i])
            indice = max(candidatos, key=lambda i: len(paginas[i][1]) / cupos[i], default=None)
            if indice is None:
                break
            cupos[indice] += 1

        bloques = []
        agrupados = False
        for (numero, _), partes, cupo in zip(paginas, fragmentos, cupos):
            bloques_pagina, agrupada = agrupar_fragmentos(
                partes, prefijo=f"pagina-{numero}", max_bloques=cupo, etiqueta_origen=f"Página {numero}",
            )
            bloques.extend(bloques_pagina)
            agrupados = agrupados or agrupada
        return bloques, agrupados

    @staticmethod
    def _renderizar_pagina(documento, indice):
        pagina = documento[indice]
        try:
            ancho, alto = pagina.get_size()
            if not all(math.isfinite(lado) and lado > 0 for lado in (ancho, alto)):
                raise DocumentError("El PDF contiene una página de tamaño inválido.")
            escala = min(2.5, 3999 / ancho, 3999 / alto)
            if escala < 0.25 or min(ancho, alto) * escala < 1:
                raise DocumentTooLargeError("Una página del PDF excede el límite de resolución.")
            bitmap = pagina.render(scale=escala)
            try:
                return bitmap.to_pil().convert("RGB")
            finally:
                bitmap.close()
        finally:
            pagina.close()

    def _extraer_imagen(self, contenido, tipo):
        formato, firma = (
            ("PNG", b"\x89PNG\r\n\x1a\n") if tipo == "image/png" else ("JPEG", b"\xff\xd8\xff")
        )
        if not contenido.startswith(firma):
            raise UnsupportedDocumentError("El contenido de la imagen no coincide con su formato.")
        try:
            with Image.open(BytesIO(contenido), formats=[formato]) as imagen:
                if imagen.width * imagen.height > MAX_IMAGE_PIXELS:
                    raise DocumentTooLargeError("La imagen supera los 16 megapíxeles.")
                with ImageOps.exif_transpose(imagen).convert("RGB") as normalizada:
                    normalizada.thumbnail((4000, 4000))
                    return self._ocr(normalizada, monotonic() + 20)
        except DocumentError:
            raise
        except Image.DecompressionBombError as error:
            raise DocumentTooLargeError("La imagen supera los 16 megapíxeles.") from error
        except (UnidentifiedImageError, OSError) as error:
            raise DocumentError("No se pudo abrir la imagen.") from error

    def _ocr(self, imagen, plazo):
        archivo = BytesIO()
        imagen.save(archivo, format="PNG")
        restante = plazo - monotonic()
        if restante <= 0:
            raise DocumentError("El OCR tardó demasiado. Sube menos páginas o una imagen más pequeña.")
        try:
            salida = subprocess.run(
                [self.tesseract, "stdin", "stdout", "-l", "spa", "--psm", "3"],
                input=archivo.getvalue(),
                capture_output=True,
                check=True,
                timeout=min(20, restante),
                env={**os.environ, "OMP_THREAD_LIMIT": "1"},
            )
        except subprocess.TimeoutExpired as error:
            raise DocumentError("El OCR tardó demasiado. Prueba con una imagen más pequeña.") from error
        except FileNotFoundError as error:
            raise OCRNoDisponible(TESSERACT_FALTANTE) from error
        except (OSError, subprocess.CalledProcessError) as error:
            self.comprobar_ocr()
            raise OCRNoDisponible("El reconocimiento de imágenes no está disponible.") from error
        return salida.stdout.decode("utf-8").strip()

    @staticmethod
    def _extraer_txt(contenido):
        try:
            texto = contenido.decode("utf-8-sig")
        except UnicodeDecodeError as error:
            raise UnsupportedDocumentError("Guarda el archivo TXT con codificación UTF-8.") from error
        if any(not letra.isprintable() and not letra.isspace() for letra in texto) or "\0" in texto:
            raise UnsupportedDocumentError("El archivo no parece ser un TXT válido.")
        return texto

    @staticmethod
    def _extraer_docx(contenido, avisos=None):
        archivo = BytesIO(contenido)
        if not is_zipfile(archivo):
            raise UnsupportedDocumentError("El archivo no es un DOCX válido.")
        try:
            with ZipFile(archivo) as paquete:
                entradas = paquete.infolist()
                if len(entradas) > 1000 or sum(entrada.file_size for entrada in entradas) > MAX_DOCX_UNCOMPRESSED:
                    raise DocumentTooLargeError("El contenido descomprimido del DOCX es demasiado grande.")
                nombres = set(paquete.namelist())
                if not {"[Content_Types].xml", "word/document.xml"} <= nombres:
                    raise UnsupportedDocumentError("El archivo no es un DOCX válido.")
                if any(entrada.flag_bits & 1 for entrada in entradas):
                    raise DocumentError("El DOCX está protegido con contraseña.")

            archivo.seek(0)
            documento = Document(archivo)
            fragmentos = []
            parrafos = []
            numero_tabla = 0
            recompuestas = 0
            for elemento in documento.iter_inner_content():
                if isinstance(elemento, Table):
                    # La tabla marca una frontera: ningún título o párrafo corto
                    # cruza esta frontera salvo al imponer el máximo de bloques.
                    fragmentos.extend(segmentar_parrafos("\n\n".join(parrafos)))
                    parrafos = []
                    numero_tabla += 1
                    filas = []
                    for fila in elemento.rows:
                        celdas = []
                        anterior = None
                        for celda in fila.cells:
                            if celda._tc is not anterior:
                                textos = []
                                for parrafo in celda.paragraphs:
                                    texto, _ = reflujo(parrafo.text)
                                    recompuestas += contar_guiones_ocr(parrafo.text)
                                    textos.append(texto)
                                celdas.append("\n".join(textos).strip())
                                anterior = celda._tc
                        filas.append(" | ".join(celdas))
                    texto_tabla = "\n".join(filas).strip()
                    if texto_tabla:
                        fragmentos.append(Fragmento(texto_tabla, f"Tabla {numero_tabla}"))
                else:
                    texto, _ = reflujo(elemento.text)
                    recompuestas += contar_guiones_ocr(elemento.text)
                    parrafos.append(texto)
            fragmentos.extend(segmentar_parrafos("\n\n".join(parrafos)))
            if avisos is not None:
                ExtractorDocumentos._avisar_guiones(avisos, recompuestas)
            return fragmentos
        except DocumentError:
            raise
        except Exception as error:
            raise DocumentError("No se pudo leer el DOCX.") from error
