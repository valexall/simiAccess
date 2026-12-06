"""Regresiones S2 con datos ficticios y propiedades reproducibles, sin modelos."""

import json
from pathlib import Path
import random
import re
import unittest
from unittest.mock import Mock

from backend.scripts.trazar_segmentacion import trazar
from backend.simiaccess.motor import EntradaNoProcesable, Motor, separar_frases
from backend.simiaccess.normalizador import normalizar_para_voz
from backend.simiaccess.segmentacion import (
    contar_guiones_ocr, dividir_para_voz, fragmentar_citas, reflujo,
    separar_oraciones, separar_parrafos_seguros, spans_protegidos,
)
from backend.simiaccess.simplificador import _fragmentar

FIXTURES = Path(__file__).parent / "fixtures" / "segmentacion"
ANTES = json.loads((FIXTURES / "resultados_diagnostico.json").read_text(encoding="utf-8"))


def leer(caso):
    return next(FIXTURES.glob(f"{caso:02d}_*.txt")).read_text(encoding="utf-8")


def textos(unidades):
    return [u.texto for u in unidades]


class CaracterizacionS2Tests(unittest.TestCase):
    def test_nueve_fixtures_nllb_con_cambios_explicitos(self):
        esperados = {nombre: datos["oraciones_nllb_simuladas"] for nombre, datos in ANTES.items()}
        # etc. cierra ante mayúscula; las otras abreviaturas siguen protegidas.
        esperados["01_abreviaturas.txt"] = [
            "El Sr. Rojas y la Dra. Ramos viven en la Av. Grau.",
            "El trámite N.° 5 cuesta S/ 35.00.", "Trae DNI, etc.", "Vuelve mañana.",
        ]
        # Cada línea estructural incluye su marcador, sin robar 1. ni 2.
        esperados["03_listas.txt"] = [
            "Requisitos:", "• Lleva tu DNI.", "• Presenta una solicitud.",
            "1. Regístrate en la oficina.", "2. Espera la confirmación.",
        ]
        # La extracción recompone oficina y el salto dentro de la primera oración.
        esperados["05_saltos_pdf.txt"] = [
            "La inscripción se realiza en la oficina de la biblioteca, donde debes presentar tu documento de identidad.",
            "El taller empieza el 15/12/2026.",
        ]
        # Los cierres van con su apertura; Espera… Ahora no se divide entre «».
        esperados["08_comillas.txt"] = [
            "La coordinadora dijo: «Trae tu DNI».", "(La entrada es gratuita.)",
            "Luego añadió: «Espera… Ahora puedes ingresar».", "Fin.",
        ]
        self.assertEqual(len(esperados), 9)
        for nombre, esperado in esperados.items():
            with self.subTest(caso=nombre):
                texto, _ = reflujo((FIXTURES / nombre).read_text(encoding="utf-8"))
                self.assertEqual(textos(separar_oraciones(texto)), esperado)
                self.assertEqual(list(separar_frases(texto)), esperado)

    def test_revision_y_citas_breves_conservan_linea_base(self):
        for nombre, antes in ANTES.items():
            with self.subTest(caso=nombre):
                actual = trazar((FIXTURES / nombre).read_text(encoding="utf-8"))["niveles"]
                if not nombre.startswith("05_"):
                    self.assertEqual([u["texto"] for u in actual["revision"]], antes["revision"])
                if not nombre.startswith(("05_", "06_")):
                    self.assertEqual([u["texto"] for u in actual["citas"]], antes["citas"])

    def test_convocatoria_identica_y_motor_recibe_ocho_unidades_originales(self):
        esperado = ANTES["09_convocatoria.txt"]["oraciones_nllb_simuladas"]
        self.assertEqual(len(esperado), 8)
        motor = Motor()
        motor.tokenizer_traduccion = Mock()
        motor.tokenizer_traduccion.encode.return_value = [1]
        motor.traductor = object()
        motor._traducir_lote = Mock(side_effect=lambda _t, _m, lote, _p: lote)
        motor.traducir(leer(9))
        self.assertEqual([s for c in motor._traducir_lote.call_args_list for s in c.args[2]], esperado)

    def test_citas_06_exactas_y_corte_en_coma(self):
        texto = leer(6).strip()
        citas = fragmentar_citas(texto)
        self.assertEqual(len(citas), 2)
        self.assertTrue(all(c.dividida_por_longitud for c in citas))
        self.assertTrue(citas[0].texto.endswith("recepción,"))
        self.assertTrue(citas[1].texto.startswith("registrar"))
        self.assertEqual(" ".join(textos(citas)), texto)
        self.assertEqual(list(_fragmentar(texto)), textos(citas))
        for cita in citas:
            self.assertEqual(texto[cita.inicio:cita.fin], cita.texto)
            self.assertLessEqual(len(cita.texto), 320)

    def test_tts_09_respeta_oraciones_y_no_corta_tras_manana(self):
        texto = leer(9)
        fragmentos = [f for p in re.split(r"\n\s*\n", texto.strip())
                      for f in dividir_para_voz(p, normalizar_para_voz)]
        self.assertEqual(len(fragmentos), 5)
        self.assertFalse(any(f.endswith("mañana,") or f.startswith("en el patio") for f in fragmentos))
        self.assertTrue(any("mañana, en el patio de la biblioteca." in f for f in fragmentos))
        oraciones = [normalizar_para_voz(u.texto) for u in separar_oraciones(texto)]
        self.assertTrue(all(any(f.startswith(o) for o in oraciones) for f in fragmentos))
        self.assertTrue(all(any(f.endswith(o) for o in oraciones) for f in fragmentos))
        self.assertTrue(all(len(f) <= 280 for f in fragmentos))


class ReglasS2Tests(unittest.TestCase):
    def test_am_pm_antes_de_mayuscula_y_varias_horas(self):
        for hora in ("9:00 a. m.", "9:00 p. m.", "9:00 a. m. y las 10:00 p. m."):
            primero = f"La actividad es a las {hora}"
            self.assertEqual(textos(separar_oraciones(primero + " El taller dura dos horas.")),
                             [primero, "El taller dura dos horas."])

    def test_abreviaturas_actuales_y_etc_interno(self):
        for abreviatura in ("Sr.", "Sra.", "Dr.", "Dra.", "Av.", "Jr.", "Ud.", "Uds.", "núm.", "pág.", "N.°", "R."):
            primero = f"Consulta {abreviatura} Ramos."
            self.assertEqual(textos(separar_oraciones(primero + " Vuelve mañana.")), [primero, "Vuelve mañana."])
        self.assertEqual(textos(separar_oraciones("Trae agua, etc. para el taller. Luego vuelve.")),
                         ["Trae agua, etc. para el taller.", "Luego vuelve."])

    def test_tipos_listas_y_numeros_no_son_final(self):
        lineas = ["REQUISITOS", "Para entrar:", "• Documento.", "- Agua.", "– Firma.", "* Copia.",
                  "· Formulario.", "1. Regístrate. Espera aquí.", "2) Espera.", "a) Confirma."]
        unidades = separar_oraciones("\n".join(lineas))
        self.assertEqual(textos(unidades), lineas)
        self.assertEqual([u.tipo for u in unidades], ["titulo", "encabezado"] + ["item"] * 8)
        self.assertEqual(textos(separar_oraciones("PRIMERA FRASE. SEGUNDA FRASE.")),
                         ["PRIMERA FRASE.", "SEGUNDA FRASE."])

    def test_delimitadores_balanceados_y_huerfanos(self):
        for abre, cierra in (("«", "»"), ("“", "”"), ("(", ")"), ("[", "]"), ('"', '"')):
            primero = f"Dice {abre}Espera… Ahora ingresa{cierra}."
            self.assertEqual(textos(separar_oraciones(primero + " Fin.")), [primero, "Fin."])
            self.assertEqual(textos(separar_oraciones(f"Dice {abre}Espera. Ahora ingresa. Fin.")),
                             [f"Dice {abre}Espera.", "Ahora ingresa.", "Fin."])
        self.assertEqual(textos(separar_oraciones("Dice «Espera (Ahora. Sigue.) y entra». Fin.")),
                         ["Dice «Espera (Ahora. Sigue.) y entra».", "Fin."])

    def test_cierres_y_aperturas_en_limite(self):
        texto = '«Listo.» “Vuelve.” (Entra.) [Espera.] "Ahora." ¡Fin! ¿Sí? Termina… Luego.'
        self.assertEqual(textos(separar_oraciones(texto)),
                         ['«Listo.»', '“Vuelve.”', '(Entra.)', '[Espera.]', '"Ahora."', '¡Fin!', '¿Sí?', 'Termina…', 'Luego.'])

    def test_parrafos_del_motor_no_rompen_parejas_ni_datos(self):
        for texto in ("Dice «Primera.\n\nSegunda». Fin.", "El precio es S/\n\n35.00. Fin."):
            self.assertEqual(textos(separar_parrafos_seguros(texto)), [texto])
            motor = Motor()
            motor.tokenizer_traduccion = Mock()
            motor.tokenizer_traduccion.encode.return_value = [1]
            motor.traductor = object()
            motor._traducir_lote = Mock(side_effect=lambda _t, _m, lote, _p: lote)
            motor.traducir(texto)
            self.assertEqual([s for c in motor._traducir_lote.call_args_list for s in c.args[2]],
                             textos(separar_oraciones(texto)))
        self.assertEqual(textos(separar_parrafos_seguros("Una.\r\nOtra.\r\n\r\nFinal.")),
                         ["Una.\r\nOtra.", "Final."])

    def test_enumeracion_corta_y_subdivision_con_prioridades(self):
        texto = "Trae agua, copia; firma: luego espera, con tu DNI y una botella."
        self.assertEqual(textos(separar_oraciones(texto)), [texto])
        unidades = separar_oraciones(texto, max_chars=35)
        self.assertEqual(unidades[0].texto, "Trae agua, copia; firma:")
        self.assertTrue(all(u.dividida_por_longitud for u in unidades))
        self.assertTrue(all(len(u.texto) <= 35 for u in unidades))
        self.assertEqual(textos(separar_oraciones("uno;dos;tres;cuatro", max_chars=8)),
                         ["uno;dos;", "tres;", "cuatro"])

    def test_spans_cubren_datos_completos(self):
        datos = ["15/12/2026", "2026-12-15", "9:00", "9:00 a. m.", "p. m.", "S/ 35.00",
                 "PEN 1.250,50", "del 10 al 12 de diciembre", "DNI", "RUC", "N.° 5",
                 "+51 900 000 001", "(01) 315-2700", "+51 (01) 315-2700",
                 "315-2700", "EXP-2026-005", "AB12-35", "EE. UU."]
        for dato in datos:
            texto = f"Dato: {dato}; revisar."
            with self.subTest(dato=dato):
                self.assertIn(dato, [texto[i:f] for i, f in spans_protegidos(texto)])

    def test_datos_cerca_del_limite_de_cita_no_se_dividen(self):
        for dato in ("S/ 35.00", "9:00 a. m.", "del 10 al 12 de diciembre", "N.° 5", "+51 900 000 001", "EXP-2026-005"):
            texto = "palabra " * 38 + dato + " y continúa con otros requisitos."
            citas = fragmentar_citas(texto)
            with self.subTest(dato=dato):
                self.assertTrue(any(dato in u.texto for u in citas))
                self.assertTrue(all(len(u.texto) <= 320 for u in citas))

    def test_citas_priorizan_parrafo_y_oracion_sobre_coma(self):
        texto = "Inicio breve.\n\n" + "palabra " * 50
        self.assertEqual(fragmentar_citas(texto)[0].texto, "Inicio breve.")
        texto = "Inicio breve. Palabra, " + "palabra, " * 50
        self.assertEqual(fragmentar_citas(texto)[0].texto, "Inicio breve.")
        # Si ya cabe, la cita sigue siendo el bloque entero, sin separar títulos.
        self.assertEqual(textos(fragmentar_citas("Título\n\nInicio breve. Fin.")), ["Título\n\nInicio breve. Fin."])

    def test_citas_de_lista_larga_no_dejan_marcadores_huerfanos(self):
        items = [f"{i}. Registra " + "palabra " * 20 + "." for i in range(1, 4)]
        citas = fragmentar_citas("Requisitos:\n" + "\n".join(items))
        self.assertTrue(all(any(item in c.texto for c in citas) for item in items))
        self.assertFalse(any(re.search(r"\b\d+\.$", c.texto) for c in citas))

    def test_reflujo_reglas_y_contadores(self):
        texto = "La ofi-\ncina abre\nhoy.\nEl taller empieza.\ncontinúa aquí."
        self.assertEqual(reflujo(texto), ("La oficina abre hoy.\nEl taller empieza. continúa aquí.", 3))
        self.assertEqual(contar_guiones_ocr(texto), 1)
        self.assertEqual(reflujo("Una\r\nlínea"), ("Una línea", 2))
        self.assertEqual(reflujo("aç-\núcar")[0], "açúcar")
        for texto in ("OFI-\ncina", "ofi-\nCina", "a-\n5", "5-\na"):
            self.assertEqual(contar_guiones_ocr(texto), 0)
            self.assertIn("-", reflujo(texto)[0])

    def test_reflujo_conserva_lineas_vacias_listas_y_titulos(self):
        texto = "REQUISITOS\ntexto inicial\ncontinúa\n\nPasos:\n• lleva agua\n1. Lleva DNI.\nHORARIO\nmañana"
        esperado = "REQUISITOS\ntexto inicial continúa\n\nPasos:\n• lleva agua\n1. Lleva DNI.\nHORARIO\nmañana"
        self.assertEqual(reflujo(texto), (esperado, 1))
        self.assertEqual(reflujo(esperado), (esperado, 0))

    def test_voz_normaliza_cada_oracion_original_y_mide_la_expansion(self):
        normalizar = Mock(side_effect=lambda s: s.lower().replace("DNI".lower(), "documento de identidad"))
        texto = "Trae DNI. Espera aquí. Luego ingresa."
        self.assertEqual(dividir_para_voz(texto, normalizar, 30),
                         ["trae documento de identidad.", "espera aquí. luego ingresa."])
        self.assertEqual([c.args[0] for c in normalizar.call_args_list],
                         ["Trae DNI.", "Espera aquí.", "Luego ingresa."])

    def test_voz_unidad_larga_prefiere_coma_y_no_trunca(self):
        self.assertEqual(dividir_para_voz("Palabras aquí, luego espera por favor.", str.lower, 23),
                         ["palabras aquí,", "luego espera por favor."])
        with self.assertRaises(EntradaNoProcesable):
            dividir_para_voz("a" * 281, str.lower)
        with self.assertRaises(EntradaNoProcesable):
            fragmentar_citas("a" * 321)

    def test_vacios_limites_y_rechazo_de_dato_indivisible(self):
        self.assertEqual(separar_oraciones(" \n\t"), [])
        self.assertEqual(fragmentar_citas(" \n\t"), [])
        self.assertEqual(dividir_para_voz(" \n\t", str.lower), [])
        for funcion in (separar_oraciones, fragmentar_citas):
            with self.assertRaises(ValueError):
                funcion("Texto", max_chars=0)
            with self.assertRaises(EntradaNoProcesable):
                funcion("del 10 al 12 de diciembre", max_chars=10)


class PropiedadesS2Tests(unittest.TestCase):
    def comprobar_unidades(self, texto, unidades, limite=None):
        # Se permite omitir solo espacios de frontera, nunca caracteres útiles.
        self.assertEqual(re.sub(r"\s", "", texto), re.sub(r"\s", "", "".join(textos(unidades))))
        anterior = 0
        spans = spans_protegidos(texto)
        for unidad in unidades:
            self.assertGreaterEqual(unidad.inicio, anterior)
            self.assertEqual(texto[unidad.inicio:unidad.fin], unidad.texto)
            self.assertTrue(unidad.texto)
            if limite:
                self.assertLessEqual(len(unidad.texto), limite)
            for corte in (unidad.inicio, unidad.fin):
                self.assertFalse(any(i < corte < f for i, f in spans), (texto, unidad, spans))
                self.assertFalse(0 < corte < len(texto) and texto[corte - 1].isalnum()
                                 and texto[corte].isalnum())
            anterior = unidad.fin

    def test_fuzz_reproducible_sin_perdida_citas_spans_palabras_e_idempotencia(self):
        azar = random.Random(20261205)
        datos = ["15/12/2026", "9:00 a. m.", "S/ 35.00", "N.° 5", "DNI", "RUC",
                 "del 10 al 12 de diciembre", "+51 900 000 001", "EXP-2026-005", "p. m."]
        for caso in range(150):
            piezas = []
            for _ in range(azar.randint(3, 14)):
                dato = azar.choice(datos)
                palabras = " ".join(azar.choices(["presenta", "documento", "copia", "agua", "firma"], k=azar.randint(2, 20)))
                piezas.append(azar.choice([f"Lleva {dato}, {palabras}.", f"Consulta «{dato}. Ahora {palabras}».",
                                           f"1. Presenta {dato}; {palabras}.", f"• Trae {dato}: {palabras}."]))
            texto = "\n\n".join(piezas)
            with self.subTest(semilla=20261205, caso=caso):
                self.comprobar_unidades(texto, separar_oraciones(texto))
                self.comprobar_unidades(texto, separar_oraciones(texto, 100), 100)
                self.comprobar_unidades(texto, fragmentar_citas(texto), 320)
                sucio = texto.replace("documento", "docu-\nmento").replace(", ", ",\n")
                limpio, _ = reflujo(sucio)
                self.assertEqual(reflujo(limpio), (limpio, 0))


if __name__ == "__main__":
    unittest.main()
