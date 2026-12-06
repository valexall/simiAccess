"""Pruebas con textos ficticios: ninguna llamada a proveedor o modelos."""

import json
import unittest

from backend.simiaccess.verificador import verificar_explicacion, verificar_traduccion


class VerificadorTests(unittest.TestCase):
    def test_restriccion_nueva_del_caso_de_demo(self):
        avisos = verificar_explicacion(
            "La biblioteca invita a personas mayores de 18 años.",
            "Solo puede participar una persona mayor de 18 años.",
        )
        self.assertIn({"warning", "restriccion_nueva"},
                      [{a["nivel"], a["tipo"]} for a in avisos])

    def test_exclusividad_existente_no_se_marca_como_nueva(self):
        self.assertEqual(verificar_explicacion(
            "Únicamente participan mayores de 18 años.", "Solo participan mayores de 18 años."
        ), [])

    def test_obligacion_nueva(self):
        self.assertIn("restriccion_nueva", [a["tipo"] for a in verificar_explicacion(
            "Puedes llevar agua.", "Es obligatorio llevar agua."
        )])

    def test_caso_limpio_no_tiene_warnings(self):
        texto = "Lleva tu DNI el 15/12/2026 a las 9:00. Hay 25 cupos."
        for verificar in (verificar_explicacion, verificar_traduccion):
            with self.subTest(funcion=verificar.__name__):
                self.assertEqual(verificar(texto, texto), [])

    def test_sigla_perdida_en_salida_simulada(self):
        avisos = verificar_traduccion("Lleva tu DNI.", "Salida simulada sin la sigla.")
        self.assertEqual([(a["nivel"], a["tipo"]) for a in avisos],
                         [("warning", "sigla_perdida")])

    def test_sigla_conservada_con_sufijo_o_minusculas(self):
        for resultado in ("DNI", "dni", "DNIabc", "Lleva tu DNI."):
            with self.subTest(resultado=resultado):
                self.assertEqual(verificar_traduccion("Lleva tu DNI.", resultado), [])

    def test_sigla_dentro_de_otra_palabra_no_cuenta(self):
        for resultado in ("ADNI", "DNIX", "identidad"):
            with self.subTest(resultado=resultado):
                self.assertEqual(verificar_traduccion("Lleva tu DNI.", resultado)[0]["tipo"],
                                 "sigla_perdida")

    def test_fecha_monto_y_hora_cambiados(self):
        avisos = verificar_traduccion(
            "Paga S/ 35.50 el 15/12/2026 a las 9:00.",
            "Salida simulada 35.50 16/12/2026 10:00.",
        )
        self.assertEqual([a["tipo"] for a in avisos], ["cifra_perdida", "cifra_nueva"])
        self.assertNotIn("35.50", " ".join(a["detalle"] for a in avisos))

    def test_fecha_y_hora_legibles_conservan_su_valor(self):
        for original, legible in (
            ("El taller será el 15/10/2026 a las 17:00.", "El taller será el 15 de octubre de 2026 a las 5 de la tarde."),
            ("El 21-09-2026 a las 17:30.", "El 21 de setiembre de 2026 a las 5:30 de la tarde."),
            ("A las 09:05.", "A las 9:05 de la mañana."),
            ("A las 12:00.", "A las 12 del mediodía."),
            ("A las 00:00.", "A las 12 a. m."),
            ("A las 23:45.", "A las 11:45 de la noche."),
            ("A las 5:30 p. m.", "A las 17:30."),
        ):
            with self.subTest(original=original):
                self.assertEqual(verificar_explicacion(original, legible), [])
                self.assertEqual(verificar_explicacion(legible, original), [])

    def test_traduccion_de_fecha_legible_sigue_comparando_cifras(self):
        # Texto de salida artificial: solo prueba conservación numérica.
        self.assertEqual(verificar_traduccion(
            "El 15 de octubre de 2026 a las 5:30 de la tarde.",
            "Salida simulada 15 mes_simulado 2026 5:30.",
        ), [])

    def test_legibilidad_no_oculta_cambio_real_de_fecha_hora_o_cantidad(self):
        for original, resultado in (
            ("El 15/10/2026.", "El 16 de octubre de 2026."),
            ("El 15/10/2026.", "El 15 de octubre de 2027."),
            ("El 15/10/2026.", "El 15 de octubre."),
            ("A las 17:30.", "A las 5 de la tarde."),
            ("A las 17:00.", "A las 5 de la mañana."),
            ("Hay 17 cupos.", "Hay 5 cupos."),
            ("Hay 5 cupos.", "A las 5 de la tarde."),
        ):
            with self.subTest(original=original):
                self.assertEqual([a["tipo"] for a in verificar_explicacion(original, resultado)],
                                 ["cifra_perdida", "cifra_nueva"])

    def test_fecha_ambigua_o_invalida_no_se_certifica_por_conversion(self):
        for original, resultado in (
            ("El 04/05/2026.", "El 4 de mayo de 2026."),
            ("El 31/02/2026.", "El 31 de febrero de 2026."),
            ("A las 25:00.", "A las 1 de la tarde."),
            ("A las 17:99.", "A las 5:59 de la tarde."),
        ):
            with self.subTest(original=original):
                self.assertTrue(verificar_explicacion(original, resultado))
                self.assertEqual(verificar_explicacion(original, original), [])

    def test_resumen_con_omisiones_tiene_info(self):
        avisos = verificar_explicacion("Hay 25 cupos. Lleva tu DNI.", "Hay un taller.")
        self.assertEqual([a["nivel"] for a in avisos], ["info", "info"])

    def test_dato_explicado_en_otra_seccion_no_es_omision(self):
        cita = "Inscríbete antes del 12/12/2026. Lleva tu DNI. Hay 25 cupos."
        texto = "Inscríbete antes del 12/12/2026."
        contexto = texto + " Lleva tu DNI. Hay lugar para 25 personas."
        self.assertEqual(verificar_explicacion(cita, texto, contexto=contexto), [])

    def test_contexto_no_oculta_omisiones_reales_ni_datos_nuevos_en_una_seccion(self):
        avisos = verificar_explicacion("Hay 25 cupos. Lleva tu DNI.", "Hay 30 cupos.",
                                      contexto="Hay 30 cupos. El taller dura 25 horas.")
        self.assertIn("cifra_nueva", [a["tipo"] for a in avisos])
        self.assertIn("sigla_perdida", [a["tipo"] for a in avisos])

    def test_cifra_nueva_en_explicacion(self):
        self.assertEqual(verificar_explicacion("Hay un taller.", "Hay 25 cupos.")[0]["tipo"],
                         "cifra_nueva")

    def test_repeticiones_generan_un_solo_aviso_por_tipo(self):
        avisos = verificar_traduccion("Lleva tu DNI, DNI. Hay 25 y 25 cupos.", "Salida simulada.")
        self.assertEqual([a["tipo"] for a in avisos], ["cifra_perdida", "sigla_perdida"])
        self.assertEqual(avisos[1]["detalle"].count("DNI"), 1)

    def test_vacios_no_certifican_ni_inventan_datos(self):
        self.assertEqual(verificar_traduccion("", ""), [])
        self.assertEqual(verificar_explicacion("", ""), [])

    def test_contrato_json_y_resultados_independientes(self):
        avisos = verificar_traduccion("Lleva tu DNI.", "Salida simulada.")
        self.assertEqual(json.loads(json.dumps(avisos)), avisos)
        self.assertEqual(set(avisos[0]), {"nivel", "tipo", "detalle"})
        avisos.clear()
        self.assertEqual(len(verificar_traduccion("Lleva tu DNI.", "Salida simulada.")), 1)

    # Limitaciones explícitas: no ampliar estos ejemplos a una garantía semántica.
    def test_numeros_con_palabras_requieren_revision(self):
        self.assertEqual(verificar_traduccion("Hay 25 cupos.", "Hay veinticinco cupos.")[0]["tipo"],
                         "cifra_perdida")

    def test_titulo_mayusculas_no_se_interpreta_como_siglas(self):
        self.assertEqual(verificar_traduccion("REQUISITOS DE INGRESO", "Salida simulada."), [])

    def test_sigla_en_texto_todo_mayusculas_es_limitacion(self):
        self.assertEqual(verificar_traduccion("LLEVA TU DNI", "Salida simulada."), [])

    def test_negacion_de_exclusividad_es_limitacion_lexica(self):
        avisos = verificar_explicacion("Hay un taller.", "No es solo para adultos.")
        self.assertEqual(avisos[0]["tipo"], "restriccion_nueva")


if __name__ == "__main__":
    unittest.main()
