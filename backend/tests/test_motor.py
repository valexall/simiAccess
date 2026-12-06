from contextlib import nullcontext
import os
import unittest
from unittest.mock import Mock, PropertyMock, patch

from backend.simiaccess.motor import TIEMPO_INFERENCIA, Motor, limitar_fragmento, separar_frases
from backend.simiaccess.normalizador import normalizar_para_voz


class MotorTests(unittest.TestCase):
    def test_preserva_abreviaturas_y_oraciones(self):
        self.assertEqual(
            list(separar_frases("La Dra. Ruiz recibe los formatos. ¿Dónde? En la Av. Grau.")),
            ["La Dra. Ruiz recibe los formatos.", "¿Dónde?", "En la Av. Grau."],
        )
        self.assertEqual(list(limitar_fragmento("uno dos tres", lambda s: len(s) <= 7)), ["uno dos", "tres"])

    def test_entrada_demasiado_larga_no_se_trunca(self):
        with self.assertRaises(ValueError):
            list(limitar_fragmento("palabraextensa", lambda s: len(s) <= 7))

    def test_sintetiza_segmentando_antes_de_normalizar_sin_modelos(self):
        motor = Motor()
        motor.torch = Mock()
        motor.torch.inference_mode.return_value = nullcontext()
        audio = Mock()
        audio.numel.return_value = 4
        audio.clamp.return_value.__mul__ = Mock(return_value=audio)
        audio.short.return_value.numpy.return_value.astype.return_value.tobytes.return_value = bytes(8)
        modelo = Mock()
        modelo.config.sampling_rate = 16000
        modelo.return_value.waveform.flatten.return_value.cpu.return_value = audio

        class Entrada(dict):
            input_ids = Mock()

            def to(self, _dispositivo):
                return self

        tokenizer = Mock(return_value=Entrada())
        motor.sintetizador = (tokenizer, modelo)
        primero = "Primera oración " + "palabra " * 20 + "."
        segundo = "Segunda oración " + "palabra " * 20 + "."
        with patch("backend.simiaccess.motor.normalizar_para_voz", side_effect=str.lower) as normalizar:
            self.assertTrue(motor.sintetizar(primero + " " + segundo).startswith(b"RIFF"))
        self.assertEqual([c.args[0] for c in normalizar.call_args_list], [primero, segundo])
        self.assertEqual([c.args[0] for c in tokenizer.call_args_list], [primero.lower(), segundo.lower()])

    def test_traduce_en_lotes_y_mantiene_el_orden_de_secciones_y_parrafos(self):
        motor = Motor()
        motor.tokenizer_traduccion = Mock()
        motor.tokenizer_traduccion.encode.return_value = [1, 2]
        motor.traductor = object()
        textos = ["Primera frase. Segunda frase.\n\nOtro párrafo.", "Nueva sección.", "Una más."]
        with patch.object(motor, "_traducir_lote", side_effect=[["u", "v", "w", "x"], ["y"]]) as lotes:
            self.assertEqual(motor.traducir_secciones(textos), ["u v\n\nw", "x", "y"])
        self.assertEqual([len(llamada.args[2]) for llamada in lotes.call_args_list], [4, 1])

    def test_primera_carga_del_modelo_no_usa_el_plazo_de_inferencia(self):
        motor = Motor()
        motor.tokenizer_traduccion = Mock()
        motor.tokenizer_traduccion.encode.return_value = [1]
        reloj = [0]

        def cargar():
            reloj[0] = 100
            return object()

        with (
            patch.object(Motor, "traductor", new_callable=PropertyMock, side_effect=cargar),
            patch("backend.simiaccess.motor.monotonic", side_effect=lambda: reloj[0]),
            patch.object(motor, "_traducir_lote", return_value=["Allin punchaw."]) as lote,
        ):
            self.assertEqual(motor.traducir("Buenos días."), "Allin punchaw.")
        self.assertEqual(lote.call_args.args[-1], 100 + TIEMPO_INFERENCIA)

    def test_acepta_padding_despues_de_fin_de_oracion_en_un_lote_torch(self):
        motor = Motor()
        motor.backend = "torch"
        motor.torch = Mock()
        motor.torch.inference_mode.return_value = nullcontext()
        tokenizer = Mock(pad_token_id=1, eos_token_id=2)
        tokenizer.return_value.to.return_value = {}
        tokenizer.decode.side_effect = ["primera", "segunda"]
        modelo = Mock()
        modelo.generate.return_value.tolist.return_value = [[2, 10, 2, 1], [2, 20, 21, 2]]
        with patch("backend.simiaccess.motor.monotonic", return_value=0):
            self.assertEqual(motor._traducir_lote(tokenizer, modelo, ["a", "b"], 75), ["primera", "segunda"])
        self.assertEqual(tokenizer.decode.call_args_list[0].args[0], [2, 10, 2])

    def test_envia_el_idioma_destino_para_cada_seccion_en_ct2(self):
        motor = Motor()
        motor.backend = "ct2"
        tokenizer = Mock(eos_token="</s>")
        tokenizer.convert_ids_to_tokens.side_effect = [["entrada1"], ["entrada2"]]
        tokenizer.decode.side_effect = ["primera", "segunda"]
        modelo = Mock()
        modelo.translate_batch.return_value = [
            Mock(hypotheses=[["quy_Latn", palabra, "</s>"]])
            for palabra in ["uno", "dos"]
        ]
        with patch("backend.simiaccess.motor.monotonic", return_value=0):
            self.assertEqual(motor._traducir_lote(tokenizer, modelo, ["a", "b"], 75), ["primera", "segunda"])
        self.assertEqual(modelo.translate_batch.call_args.kwargs["target_prefix"], [["quy_Latn"], ["quy_Latn"]])

    def test_normaliza_fecha_y_monto_peruanos(self):
        self.assertEqual(
            normalizar_para_voz("S/ 1.250,50"),
            "waranqa iskay pachak pichqa chunka coma pichqa chusaq sulis",
        )
        fecha = normalizar_para_voz("15/12/2026")
        self.assertEqual(fecha, normalizar_para_voz("2026-12-15"))
        self.assertEqual(fecha, "chunka pichqayuq punchaw, chunka iskayniyuq killa, iskay waranqa iskay chunka suqtayuq wata")
        self.assertEqual(normalizar_para_voz("9:00; 09:15"), "isqun ura; isqun ura chunka pichqayuq minutu")

    def test_normaliza_siglas_codigos_y_porcentajes(self):
        self.assertEqual(
            normalizar_para_voz("DNI 00458912. 50 %. 315-2700"),
            "di ini i chusaq chusaq tawa pichqa pusaq isqun huk iskay. pichqa chunka por ciento. kimsa huk pichqa, iskay qanchis chusaq chusaq",
        )
        with patch.dict(os.environ, {"SIMIACCESS_TTS_REPLACEMENTS": '{"DNI":"de ene i"}'}):
            self.assertEqual(normalizar_para_voz("DNI"), "de ene i")
