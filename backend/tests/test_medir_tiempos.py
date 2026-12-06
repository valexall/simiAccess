import unittest

from backend.scripts.medir_tiempos import formatear_tabla, resumir


class MedicionTests(unittest.TestCase):
    def test_frio_no_se_mezcla_con_caliente(self):
        resultado = resumir([{"segundos": 100}, {"segundos": 10}, {"segundos": 20}])
        self.assertEqual(resultado, {"frio_s": 100, "caliente_media_s": 15,
            "caliente_min_s": 10, "caliente_max_s": 20, "repeticiones_calientes": 2})

    def test_sin_repeticiones_no_inventa_promedio(self):
        self.assertIsNone(resumir([])["frio_s"])
        resultado = resumir([{"segundos": 12}])
        self.assertEqual(resultado["frio_s"], 12)
        self.assertIsNone(resultado["caliente_media_s"])
        self.assertEqual(resultado["repeticiones_calientes"], 0)

    def test_tabla_contiene_tiempos_tamano_y_memoria(self):
        tabla = formatear_tabla([{"backend": "torch", "etapas": {"audio": [
            {"segundos": 100.125, "wav_bytes": 1400, "pico_proceso_bytes": 9000},
            {"segundos": 20, "wav_bytes": 1300, "pico_proceso_bytes": 10000},
        ], "explicacion": []}}])
        filas = [[celda.strip() for celda in fila.split("|")] for fila in tabla.splitlines()]
        self.assertEqual(filas[1], ["torch", "audio", "100.12", "20.00", "1", "1400", "10000"])
        self.assertEqual(filas[2][2:5], ["—", "—", "0"])

    def test_tabla_vacia_incluye_encabezado(self):
        tabla = formatear_tabla([])
        self.assertIn("Frío (s)", tabla)
        self.assertEqual(len(tabla.splitlines()), 1)
