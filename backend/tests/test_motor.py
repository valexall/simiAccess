import os
import unittest
from unittest.mock import patch

from backend.simiaccess.motor import limitar_fragmento, separar_frases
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
