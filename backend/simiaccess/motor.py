"""Motores locales de traducción y voz de SimiAccess."""

from functools import cached_property
from io import BytesIO
from itertools import islice
import os
import re
from time import monotonic
import wave

from .normalizador import normalizar_para_voz

BASE_TRADUCCION = "facebook/nllb-200-distilled-600M"
BASE_VOZ = "facebook/mms-tts-quy"
ORIGEN = "spa_Latn"
DESTINO = "quy_Latn"
MAX_ENTRADA_NLLB = 512
MAX_SALIDA_NLLB = 256
TIEMPO_INFERENCIA = 75
TAMANO_LOTE_NLLB = 4
MENSAJE_TIEMPO_TRADUCCION = "La traducción tardó demasiado. Reintenta la traducción."
MENSAJE_TRADUCCION_INCOMPLETA = "El modelo no terminó la traducción de una sección. Puedes reintentar."
CORTE_FRASE = re.compile(r"(?<=[!?…])\s+|(?<=\.)\s+(?=[¿¡A-ZÁÉÍÓÚÜÑ])")
ABREVIATURA = re.compile(r"\b(?:Sr|Sra|Dr|Dra|Av|Jr|Uds?|núm|pág|etc|[A-Z])\.$", re.I)


class EntradaNoProcesable(ValueError):
    """El texto contiene una entrada que el modelo no puede procesar."""


class InferenciaIncompleta(RuntimeError):
    """El modelo no devolvió un resultado válido y completo."""


class TiempoInferenciaAgotado(TimeoutError):
    """El modelo agotó el tiempo de procesamiento."""


def _comprobar_plazo(plazo, mensaje):
    if monotonic() >= plazo:
        raise TiempoInferenciaAgotado(mensaje)


def separar_frases(texto):
    inicio = 0
    for corte in CORTE_FRASE.finditer(texto):
        frase = texto[inicio:corte.start()].strip()
        if frase and not ABREVIATURA.search(frase):
            yield frase
            inicio = corte.end()
    if resto := texto[inicio:].strip():
        yield resto


def limitar_fragmento(frase, cabe):
    if cabe(frase):
        yield frase
        return
    actual = ""
    for palabra in frase.split():
        candidato = f"{actual} {palabra}".strip()
        if cabe(candidato):
            actual = candidato
            continue
        if actual:
            yield actual
        if not cabe(palabra):
            raise EntradaNoProcesable("Una palabra o código supera el límite del modelo. Revisa ese fragmento.")
        actual = palabra
    if actual:
        yield actual


class Motor:
    def __init__(self):
        self.nombre_nllb = os.getenv("SIMIACCESS_TRANSLATION_MODEL", BASE_TRADUCCION)
        self.revision_nllb = os.getenv("SIMIACCESS_TRANSLATION_REVISION") or None
        self.revision_voz = os.getenv("SIMIACCESS_TTS_REVISION") or None
        self.backend = os.getenv("SIMIACCESS_TRANSLATION_BACKEND", "torch")
        self.beams = int(os.getenv("SIMIACCESS_TRANSLATION_BEAMS", "4"))
        self.ritmo = float(os.getenv("SIMIACCESS_TTS_RATE", "1.0"))
        self.hilos = int(os.getenv("SIMIACCESS_CPU_THREADS", "2"))
        self.dispositivo = os.getenv("SIMIACCESS_DEVICE", "cpu")
        if self.backend not in {"torch", "ct2"} or not 1 <= self.beams <= 5 or self.hilos < 1:
            raise ValueError("Configuración del motor de traducción inválida.")
        if not 0.7 <= self.ritmo <= 1.3:
            raise ValueError("SIMIACCESS_TTS_RATE debe estar entre 0.7 y 1.3.")

    @cached_property
    def torch(self):
        import torch

        torch.set_num_threads(self.hilos)
        return torch

    @cached_property
    def tokenizer_traduccion(self):
        from transformers import NllbTokenizer

        tokenizer = NllbTokenizer.from_pretrained(
            self.nombre_nllb, revision=self.revision_nllb, src_lang=ORIGEN
        )
        if tokenizer.convert_tokens_to_ids(DESTINO) == tokenizer.unk_token_id:
            raise ValueError("El traductor no reconoce el idioma quechua ayacuchano.")
        return tokenizer

    @cached_property
    def traductor(self):
        if self.backend == "ct2":
            from ctranslate2 import Translator

            directorio = os.environ["SIMIACCESS_CT2_MODEL_DIR"]
            return Translator(directorio, device="cpu", compute_type="int8", intra_threads=self.hilos)
        from transformers import AutoModelForSeq2SeqLM

        self.torch
        return AutoModelForSeq2SeqLM.from_pretrained(
            self.nombre_nllb, revision=self.revision_nllb, trust_remote_code=False
        ).eval().to(self.dispositivo)

    def traducir_secciones(self, secciones):
        tokenizer = self.tokenizer_traduccion
        modelo = self.traductor
        segmentos = []
        tamanos_por_seccion = []
        for texto in secciones:
            tamanos_parrafos = []
            for parrafo in re.split(r"\n\s*\n", texto.strip()):
                fragmentos = [
                    segmento
                    for frase in separar_frases(parrafo)
                    for segmento in limitar_fragmento(
                        frase, lambda s: len(tokenizer.encode(s, verbose=False)) <= MAX_ENTRADA_NLLB
                    )
                ]
                if fragmentos:
                    segmentos.extend(fragmentos)
                    tamanos_parrafos.append(len(fragmentos))
            if not tamanos_parrafos:
                raise EntradaNoProcesable("Una sección no tiene texto para traducir.")
            tamanos_por_seccion.append(tamanos_parrafos)

        plazo = monotonic() + TIEMPO_INFERENCIA
        traducciones = []
        for inicio in range(0, len(segmentos), TAMANO_LOTE_NLLB):
            lote = segmentos[inicio:inicio + TAMANO_LOTE_NLLB]
            traducciones.extend(self._traducir_lote(tokenizer, modelo, lote, plazo))

        ordenadas = iter(traducciones)
        return ["\n\n".join(" ".join(islice(ordenadas, n)) for n in parrafos) for parrafos in tamanos_por_seccion]

    def traducir(self, texto):
        return self.traducir_secciones([texto])[0]

    def _traducir_lote(self, tokenizer, modelo, segmentos, plazo):
        _comprobar_plazo(plazo, MENSAJE_TIEMPO_TRADUCCION)
        if self.backend == "ct2":
            tokens = [tokenizer.convert_ids_to_tokens(tokenizer.encode(segmento)) for segmento in segmentos]
            resultados = modelo.translate_batch(
                tokens,
                target_prefix=[[DESTINO] for _ in segmentos],
                beam_size=self.beams,
                max_input_length=0,
                max_decoding_length=MAX_SALIDA_NLLB,
                return_end_token=True,
            )
            _comprobar_plazo(plazo, MENSAJE_TIEMPO_TRADUCCION)
            secuencias = []
            for resultado in resultados:
                tokens = resultado.hypotheses[0]
                if tokens[:1] != [DESTINO] or tokens[-1:] != [tokenizer.eos_token]:
                    raise InferenciaIncompleta(MENSAJE_TRADUCCION_INCOMPLETA)
                secuencias.append(tokenizer.convert_tokens_to_ids(tokens[1:-1]))
        else:
            entrada = tokenizer(segmentos, padding=True, return_tensors="pt").to(self.dispositivo)
            with self.torch.inference_mode():
                salidas = modelo.generate(
                    **entrada,
                    forced_bos_token_id=tokenizer.convert_tokens_to_ids(DESTINO),
                    max_new_tokens=MAX_SALIDA_NLLB,
                    num_beams=self.beams,
                    max_time=max(0.01, plazo - monotonic()),
                )
            _comprobar_plazo(plazo, MENSAJE_TIEMPO_TRADUCCION)
            secuencias = salidas.tolist()
            for ids in secuencias:
                while ids and ids[-1] == tokenizer.pad_token_id:
                    ids.pop()
                if not ids or ids[-1] != tokenizer.eos_token_id or len(ids) > MAX_SALIDA_NLLB:
                    raise InferenciaIncompleta(MENSAJE_TRADUCCION_INCOMPLETA)

        if len(secuencias) != len(segmentos):
            raise InferenciaIncompleta(MENSAJE_TRADUCCION_INCOMPLETA)
        textos = [tokenizer.decode(ids, skip_special_tokens=True).strip() for ids in secuencias]
        if not all(textos):
            raise InferenciaIncompleta("El modelo devolvió una traducción vacía. Puedes reintentar.")
        return textos

    @cached_property
    def sintetizador(self):
        from transformers import AutoTokenizer, VitsModel

        tokenizer = AutoTokenizer.from_pretrained(BASE_VOZ, revision=self.revision_voz)
        modelo = VitsModel.from_pretrained(
            BASE_VOZ, revision=self.revision_voz, speaking_rate=self.ritmo, use_safetensors=True
        ).eval().to(self.dispositivo)
        return tokenizer, modelo

    def sintetizar(self, texto):
        torch = self.torch
        tokenizer, modelo = self.sintetizador
        texto = normalizar_para_voz(texto)
        frecuencia = modelo.config.sampling_rate
        archivo = BytesIO()
        plazo = monotonic() + TIEMPO_INFERENCIA
        muestras_totales = 0
        with wave.open(archivo, "wb") as wav:
            wav.setparams((1, 2, frecuencia, 0, "NONE", "not compressed"))
            for parrafo in re.split(r"\n\s*\n", texto.strip()):
                nueva_seccion = True
                for frase in separar_frases(parrafo):
                    for segmento in limitar_fragmento(frase, lambda s: len(s) <= 280):
                        _comprobar_plazo(plazo, "La voz tardó demasiado. Puedes reintentar el audio.")
                        entrada = tokenizer(segmento, return_tensors="pt").to(self.dispositivo)
                        if not entrada.input_ids.numel():
                            raise EntradaNoProcesable("El texto tiene caracteres que el modelo de voz no puede leer.")
                        with torch.inference_mode():
                            audio = modelo(**entrada).waveform.flatten().cpu()
                        _comprobar_plazo(plazo, "La voz tardó demasiado. Puedes reintentar el audio.")
                        if not audio.numel() or not torch.isfinite(audio).all():
                            raise InferenciaIncompleta("El modelo no devolvió audio válido. Puedes reintentar.")
                        pausa = int(frecuencia * (0.34 if nueva_seccion else 0.14)) if muestras_totales else 0
                        muestras_totales += pausa + audio.numel()
                        if muestras_totales > 240 * frecuencia:
                            raise EntradaNoProcesable("El audio supera los cuatro minutos.")
                        if pausa:
                            wav.writeframesraw(bytes(pausa * 2))
                        muestras = (audio.clamp(-1, 1) * 32767).short().numpy().astype("<i2")
                        wav.writeframesraw(muestras.tobytes())
                        nueva_seccion = False
        if not muestras_totales:
            raise InferenciaIncompleta("El modelo no generó audio para este texto. Puedes reintentar.")
        return archivo.getvalue()

    def precargar(self):
        self.traducir("Buenos días.")
        self.sintetizar("Allin punchaw.")
