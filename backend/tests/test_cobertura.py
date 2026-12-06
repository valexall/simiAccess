"""Posibles omisiones sobre texto ficticio; no se ejecutan modelos."""

import unittest

from backend.simiaccess.contratos import BloqueRevisado, Explicacion
from backend.simiaccess.verificador import revisar_cobertura


class CoberturaTests(unittest.TestCase):
    def revisar(self, originales, explicados):
        bloques = [BloqueRevisado(id=f"documento-{i}", texto=t) for i, t in enumerate(originales)]
        secciones = Explicacion(secciones=[{
            "tipo": "resumen" if i == 0 else "dato", "texto": texto,
            "fuente": {"bloque_id": f"documento-{bloque}", "cita": cita},
        } for i, (bloque, cita, texto) in enumerate(explicados)]).secciones
        resultado = revisar_cobertura(bloques, secciones)
        for hallazgo in resultado:
            fuente = hallazgo["fuente"]
            bloque = next(b for b in bloques if b.id == fuente["bloque_id"])
            self.assertIn(fuente["cita"], bloque.texto)
            self.assertLessEqual(len(fuente["cita"]), 320)
        return resultado

    def test_fecha_no_oculta_hora_y_prorroga_omitidas(self):
        original = "Inscríbete hasta el 15/10/2026 a las 17:00, sin prórroga."
        revision = self.revisar([original], [(0, original, "Inscríbete hasta el 15/10/2026.")])
        self.assertEqual(len(revision), 1)
        motivos = " ".join(revision[0]["motivos"])
        self.assertIn("17:00", motivos)
        self.assertIn("plazo sin ampliación", motivos)

    def test_conserva_tipo_de_copia_y_vigencia(self):
        original = "Presenta una copia simple de tu DNI vigente."
        revision = self.revisar([original], [(0, original, "Lleva tu DNI.")])
        motivos = " ".join(revision[0]["motivos"])
        for dato in ("copia", "tipo de copia", "vigencia"):
            self.assertIn(dato, motivos)
        self.assertEqual(self.revisar([original], [(0, original, original)]), [])

    def test_detecta_requisito_de_bloque_nunca_seleccionado(self):
        resumen = "Hay un taller de huertos."
        requisito = "Adjunta una constancia de residencia."
        revision = self.revisar([resumen, requisito], [(0, resumen, resumen)])
        self.assertEqual(len(revision), 1)
        self.assertEqual(revision[0]["fuente"]["bloque_id"], "documento-1")
        self.assertIn("posible requisito", revision[0]["motivos"][0])

    def test_lista_de_requisitos_sin_verbo(self):
        resumen = "Hay un taller."
        revision = self.revisar([resumen, "Requisitos:\n- Constancia de residencia\n- Fotografía reciente"],
                                [(0, resumen, resumen)])
        self.assertEqual(len(revision), 2)
        self.assertTrue(all("documento-1" == r["fuente"]["bloque_id"] for r in revision))

    def test_datos_repartidos_en_secciones_no_son_omisiones(self):
        original = "Hay 25 cupos. Lleva tu DNI."
        self.assertEqual(self.revisar([original], [(0, original, "Hay 25 cupos."),
                                                   (0, original, "Lleva tu DNI.")]), [])

    def test_cifra_en_otro_bloque_no_certifica_cobertura(self):
        uno, dos = "Hay 25 cupos.", "Paga 25 soles."
        revision = self.revisar([uno, dos], [(0, uno, uno)])
        self.assertEqual(len(revision), 1)
        self.assertEqual(revision[0]["fuente"]["cita"], dos)

    def test_titulo_con_datos_no_se_omite(self):
        resumen = "Hay un taller."
        fecha = "FECHA LÍMITE: 15/10/2026 A LAS 17:00"
        requisito = "Se exige una constancia de residencia."
        revision = self.revisar([resumen, fecha, requisito], [(0, resumen, resumen)])
        self.assertEqual(len(revision), 2)
        self.assertIn("17:00", " ".join(revision[0]["motivos"]))
        self.assertIn("posible requisito", " ".join(revision[1]["motivos"]))

    def test_alerta_no_certifica_equivalencias_ni_negaciones(self):
        original = "No se admiten expedientes incompletos."
        revision = self.revisar([original], [(0, original, "Se admiten expedientes incompletos.")])
        self.assertIn("negación", " ".join(revision[0]["motivos"]))
        fecha = "El taller será el 15/10/2026."
        self.assertEqual(self.revisar([fecha], [(0, fecha, "El taller será el 15 de octubre de 2026.")]), [])
        self.assertTrue(self.revisar([fecha], [(0, fecha, "El taller será el 15 de octubre.")]))

    def test_cita_larga_se_reparte_sin_perder_texto_original(self):
        resumen = "Hay un taller."
        requisito = "Presenta " + "documentación adicional " * 20 + "vigente."
        revision = self.revisar([resumen, requisito], [(0, resumen, resumen)])
        self.assertGreater(len(revision), 1)
        self.assertEqual(" ".join(r["fuente"]["cita"] for r in revision), requisito)


if __name__ == "__main__":
    unittest.main()
