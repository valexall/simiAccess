import unittest

from backend.simiaccess.segmentacion import construir_bloques


def parrafos_de_prueba(cantidad):
    return [(f"Párrafo {indice}: " + "Contenido para revisar sin perder información. " * 3).strip()
            for indice in range(1, cantidad + 1)]


class SegmentacionTests(unittest.TestCase):
    def test_orden_ids_y_texto_completo(self):
        # Al unir bloques ya recortados se recupera el texto normalizado.
        texto = "\n\n".join(parrafos_de_prueba(4)).strip()
        bloques = construir_bloques(texto)
        self.assertEqual([bloque["id"] for bloque in bloques], [f"documento-{i}" for i in range(1, 5)])
        self.assertEqual([bloque["etiqueta"] for bloque in bloques], [f"Párrafo {i}" for i in range(1, 5)])
        self.assertEqual("\n\n".join(bloque["texto"] for bloque in bloques), texto)

    def test_normaliza_saltos_sin_cambiar_espacios_interiores(self):
        texto = "  Encabezado\r\n\r\nTexto con  espacios.  \rOtra línea.\r\n\t\r\n\r\nFinal.  "
        bloques = construir_bloques(texto)
        self.assertEqual("\n\n".join(bloque["texto"] for bloque in bloques),
                         "Encabezado\n\nTexto con  espacios.  \nOtra línea.\n\nFinal.")

    def test_titulo_se_une_al_siguiente_y_da_la_etiqueta(self):
        parrafos = parrafos_de_prueba(2)
        texto = "Requisitos para inscribirse\n\n" + "\n\n".join(parrafos)
        bloques = construir_bloques(texto)
        self.assertEqual(len(bloques), 2)
        self.assertEqual(bloques[0]["etiqueta"], "Requisitos para inscribirse")
        self.assertTrue(bloques[0]["texto"].startswith("Requisitos para inscribirse\n\nPárrafo 1:"))
        self.assertEqual("\n\n".join(bloque["texto"] for bloque in bloques), texto)

    def test_parrafos_cortos_se_unen_al_vecino(self):
        primero, segundo = [texto.strip() for texto in parrafos_de_prueba(2)]
        texto = "Breve.\n\n" + primero + "\n\nSí.\n\n" + segundo + "\n\nFin."
        bloques = construir_bloques(texto)
        self.assertEqual(len(bloques), 2)
        self.assertEqual(bloques[0]["texto"], "Breve.\n\n" + primero)
        self.assertEqual(bloques[1]["texto"], "Sí.\n\n" + segundo + "\n\nFin.")

    def test_once_o_mas_parrafos_cumplen_maximo_sin_perder_texto(self):
        for cantidad in (11, 27, 101):
            texto = "\n\n".join(parrafos_de_prueba(cantidad)).strip()
            with self.subTest(cantidad=cantidad):
                bloques = construir_bloques(texto)
                self.assertEqual(len(bloques), 10)
                self.assertEqual(len({bloque["id"] for bloque in bloques}), 10)
                self.assertEqual("\n\n".join(bloque["texto"] for bloque in bloques), texto)

    def test_maximo_personalizado_y_prefijo(self):
        texto = "\n\n".join(parrafos_de_prueba(13)).strip()
        for maximo in (1, 3, 10):
            with self.subTest(maximo=maximo):
                bloques = construir_bloques(texto, prefijo="seccion", max_bloques=maximo)
                self.assertEqual(len(bloques), maximo)
                self.assertEqual(bloques[0]["id"], "seccion" if maximo == 1 else "seccion-1")
                self.assertEqual("\n\n".join(bloque["texto"] for bloque in bloques), texto)

    def test_un_parrafo_conserva_id_documento(self):
        self.assertEqual(construir_bloques("  Un párrafo.  "), [
            {"id": "documento", "etiqueta": "Párrafo 1", "texto": "Un párrafo."},
        ])

    def test_etiqueta_del_titulo_tiene_maximo_razonable(self):
        titulo = "Título " + "x" * 70
        bloques = construir_bloques(titulo + "\n\n" + parrafos_de_prueba(1)[0])
        self.assertLessEqual(len(bloques[0]["etiqueta"]), 60)
        self.assertTrue(bloques[0]["etiqueta"].endswith("…"))
        self.assertIn(titulo, bloques[0]["texto"])

    def test_vacio_y_maximo_invalido(self):
        self.assertEqual(construir_bloques(" \r\n\t"), [])
        for maximo in (0, -1):
            with self.subTest(maximo=maximo), self.assertRaises(ValueError):
                construir_bloques("Texto.", max_bloques=maximo)


if __name__ == "__main__":
    unittest.main()
