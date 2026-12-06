import os
import unittest
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from backend.simiaccess.api import crear_app
from backend.simiaccess.contratos import Explicacion


class AvisosAPITests(unittest.TestCase):
    def setUp(self):
        variables = patch.dict(os.environ, {"SIMIACCESS_REQUIRE_ORIGIN": "0"})
        variables.start()
        self.addCleanup(variables.stop)
        self.motor = Mock()
        self.proveedor = Mock()
        self.cliente = TestClient(crear_app(motor=self.motor, simplificador=self.proveedor, precargar=False))
        self.addCleanup(self.cliente.close)

    def explicar(self, pares):
        self.proveedor.explicar.return_value = Explicacion(secciones=[{
            "tipo": "resumen" if i == 0 else "dato", "texto": texto,
            "fuente": {"bloque_id": "documento", "cita": cita},
        } for i, (cita, texto) in enumerate(pares)])
        return self.cliente.post("/api/explicar", json={"consentimiento": True,
            "bloques": [{"id": "documento", "texto": " ".join(c for c, _ in pares)}]})

    def test_restriccion_nueva_y_lista_paralela(self):
        r = self.explicar([("Invita a personas mayores de 18 años.",
                           "Solo puede participar una persona mayor de 18 años."),
                          ("Hay un taller.", "Hay un taller.")])
        self.assertEqual(r.status_code, 200)
        self.assertEqual(set(r.json()), {"secciones", "avisos"})
        self.assertEqual(len(r.json()["avisos"]), 2)
        self.assertEqual(r.json()["avisos"][0][0]["tipo"], "restriccion_nueva")
        self.assertEqual(r.json()["avisos"][1], [])

    def test_traduccion_sin_dni(self):
        self.motor.traducir_secciones.return_value = ["Salida simulada."]
        r = self.cliente.post("/api/traducir", json={"secciones": ["Lleva tu DNI."]})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["avisos"][0][0]["tipo"], "sigla_perdida")
        self.assertEqual(r.json()["avisos"][0][0]["nivel"], "warning")

    def test_limpio_en_ambas_etapas(self):
        texto = "Hay 25 cupos. Lleva tu DNI."
        self.assertEqual(self.explicar([(texto, texto)]).json()["avisos"], [[]])
        self.motor.traducir_secciones.return_value = [texto]
        self.assertEqual(self.cliente.post("/api/traducir", json={"secciones": [texto]}).json()["avisos"], [[]])

    def test_no_alerta_por_dni_y_cupos_presentes_en_otras_secciones(self):
        cita = "Inscríbete antes del 12/12/2026. Lleva tu DNI. Hay 25 cupos."
        r = self.explicar([(cita, "Inscríbete antes del 12/12/2026."),
                          (cita, "Lleva tu DNI. Hay 25 cupos.")])
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["avisos"], [[], []])

    def test_fallo_aislado_por_seccion_y_sin_datos_en_logs(self):
        respaldo = [{"nivel": "info", "tipo": "verificacion_no_disponible",
            "detalle": "No se pudo comprobar automáticamente: revisa los datos en el documento original."}]
        for ruta, funcion in [("/api/explicar", "verificar_explicacion"),
                              ("/api/traducir", "verificar_traduccion")]:
            with self.subTest(ruta=ruta), patch("backend.simiaccess.api." + funcion,
                    side_effect=[RuntimeError("contenido privado de prueba"), []]), \
                    patch("backend.simiaccess.api.log") as log:
                if ruta.endswith("explicar"):
                    r = self.explicar([("Texto ficticio.", "Texto ficticio.")] * 2)
                else:
                    self.motor.traducir_secciones.return_value = ["Salida simulada."] * 2
                    r = self.cliente.post(ruta, json={"secciones": ["Texto ficticio."] * 2})
                self.assertEqual(r.status_code, 200)
                self.assertEqual(r.json()["avisos"], [respaldo, []])
                self.assertNotIn("contenido privado", str(log.mock_calls))
                self.assertNotIn("Texto ficticio", str(log.mock_calls))

    def test_traduccion_con_numero_de_secciones_incorrecto(self):
        self.motor.traducir_secciones.return_value = ["Salida simulada."]
        self.assertEqual(self.cliente.post("/api/traducir", json={"secciones": ["Uno.", "Dos."]}).status_code, 502)

    def test_cobertura_incluye_requisito_sin_seccion_y_su_cita(self):
        self.proveedor.explicar.return_value = Explicacion(secciones=[{
            "tipo": "resumen", "texto": "Hay un taller.",
            "fuente": {"bloque_id": "documento", "cita": "Hay un taller."},
        }])
        r = self.cliente.post("/api/explicar", json={"consentimiento": True,
            "bloques": [{"id": "documento", "texto": "Hay un taller. Lleva una copia simple de tu DNI."}]})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["revision"][0]["fuente"], {
            "bloque_id": "documento", "cita": "Lleva una copia simple de tu DNI.",
        })

    def test_fallo_de_cobertura_conserva_resultado_y_no_expone_excepcion(self):
        with patch("backend.simiaccess.api.revisar_cobertura", side_effect=RuntimeError("dato privado")):
            r = self.explicar([("Hay un taller.", "Hay un taller.")])
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["avisos"][0][0]["tipo"], "cobertura_no_disponible")
        self.assertNotIn("dato privado", r.text)
