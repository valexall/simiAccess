from io import BytesIO
import json
import os
import unittest
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from backend.simiaccess.api import crear_app
from backend.simiaccess.contratos import BloqueRevisado
from backend.simiaccess.documentos import MAX_DOCUMENT_BYTES
from backend.simiaccess.simplificador import ErrorSimplificacion, Simplificador

ORIGEN = "http://127.0.0.1:5173"
RESPUESTA = {
    "secciones": [
        {"tipo": "resumen", "texto": "Hay un taller de huertos.",
         "fuente": {"bloque_id": "documento", "cita": "taller de huertos"}},
        {"tipo": "paso", "texto": "Lleva tu DNI.",
         "fuente": {"bloque_id": "documento", "cita": "Lleva tu DNI"}},
    ]
}
TEXTO = "Hay un taller de huertos. Lleva tu DNI."


def respuesta_proveedor(datos=RESPUESTA, motivo="stop"):
    return BytesIO(json.dumps({
        "choices": [{"finish_reason": motivo, "message": {"content": json.dumps(datos)}}]
    }).encode("utf-8"))


class FlujoTests(unittest.TestCase):
    def setUp(self):
        variables = patch.dict(os.environ, {
            "SIMIACCESS_LLM_BASE_URL": "https://api.groq.com/openai/v1",
            "SIMIACCESS_LLM_MODEL": "openai/gpt-oss-20b",
            "SIMIACCESS_LLM_API_KEY": "clave-ficticia",
            "SIMIACCESS_WEB_ORIGIN": ORIGEN,
        })
        variables.start()
        self.addCleanup(variables.stop)
        self.proveedor = Simplificador()
        self.proveedor.opener = Mock()
        self.proveedor.opener.open.side_effect = lambda *_args, **_kwargs: respuesta_proveedor()
        self.motor = Mock()
        self.motor.traducir_secciones.return_value = ["Tarpuy yachachikuy.", "DNIykita apay."]
        self.motor.sintetizar.return_value = b"RIFFcontenido"
        self.cliente = TestClient(crear_app(simplificador=self.proveedor, motor=self.motor, precargar=False))
        self.addCleanup(self.cliente.close)
        self.datos = {"consentimiento": True, "bloques": [{"id": "documento", "texto": TEXTO}]}

    def test_flujo_de_txt_a_audio(self):
        extraido = self.cliente.post(
            "/api/extraer", content=TEXTO.encode(), headers={"Content-Type": "text/plain", "Origin": ORIGEN}
        )
        self.assertEqual(extraido.status_code, 200)
        self.assertEqual(extraido.headers["access-control-allow-origin"], ORIGEN)
        self.assertTrue(extraido.headers["cache-control"] == "no-store")
        bloques = [{"id": bloque["id"], "texto": bloque["texto"]} for bloque in extraido.json()["bloques"]]
        explicacion = self.cliente.post("/api/explicar", json={"consentimiento": True, "bloques": bloques})
        self.assertEqual(explicacion.status_code, 200)
        self.assertEqual(explicacion.json(), RESPUESTA)
        traducido = self.cliente.post("/api/traducir", json={
            "secciones": [seccion["texto"] for seccion in explicacion.json()["secciones"]]
        })
        self.assertEqual(traducido.status_code, 200)
        audio = self.cliente.post("/api/audio", json=traducido.json())
        self.assertEqual(audio.status_code, 200)
        self.assertEqual(audio.headers["content-type"], "audio/wav")
        self.motor.sintetizar.assert_called_once_with("Tarpuy yachachikuy.\n\nDNIykita apay.")
        envio = self.proveedor.opener.open.call_args.args[0]
        self.assertEqual(json.loads(json.loads(envio.data)["messages"][1]["content"]), bloques)

    def test_no_contacta_al_proveedor_sin_consentimiento(self):
        respuesta = self.cliente.post("/api/explicar", json={**self.datos, "consentimiento": False})
        self.assertEqual(respuesta.status_code, 403)
        self.proveedor.opener.open.assert_not_called()

    def test_rechaza_origen_y_payload_excesivo(self):
        prohibido = self.cliente.post("/api/explicar", json=self.datos, headers={"Origin": "https://otra.test"})
        self.assertEqual(prohibido.status_code, 403)
        grande = self.cliente.post(
            "/api/extraer", content=b"a",
            headers={"Content-Type": "text/plain", "Content-Length": str(MAX_DOCUMENT_BYTES + 1)},
        )
        self.assertEqual(grande.status_code, 413)
        self.proveedor.opener.open.assert_not_called()

    def test_sin_cita_o_con_proveedor_caido_reintenta(self):
        fuente = {"bloque_id": "pagina-99", "cita": "La cita no existe"}
        inventada = {"secciones": [{**RESPUESTA["secciones"][0], "fuente": fuente}]}
        self.proveedor.opener.open.side_effect = [OSError(), respuesta_proveedor(inventada), respuesta_proveedor()]
        for estado in (502, 502, 200):
            respuesta = self.cliente.post("/api/explicar", json=self.datos)
            self.assertEqual(respuesta.status_code, estado)

    def test_proveedor_devuelve_texto_truncado(self):
        self.proveedor.opener.open.side_effect = None
        self.proveedor.opener.open.return_value = respuesta_proveedor(motivo="length")
        with self.assertRaises(ErrorSimplificacion):
            self.proveedor.explicar([BloqueRevisado(id="documento", texto=TEXTO)])

    def test_falla_solo_la_etapa_de_audio(self):
        self.motor.sintetizar.side_effect = [RuntimeError("detalle privado"), b"RIFF"]
        datos = {"secciones": ["Tarpuy yachachikuy."]}
        fallo = self.cliente.post("/api/audio", json=datos)
        self.assertEqual(fallo.status_code, 500)
        self.assertNotIn("detalle privado", fallo.text)
        self.assertEqual(self.cliente.post("/api/audio", json=datos).status_code, 200)

    def test_limite_llm_no_bloquea_extraccion(self):
        with patch.dict(os.environ, {"SIMIACCESS_MAX_LLM_PER_HOUR": "1"}):
            with TestClient(crear_app(simplificador=self.proveedor, motor=self.motor)) as cliente:
                self.assertEqual(cliente.post("/api/explicar", json=self.datos).status_code, 200)
                self.assertEqual(cliente.post("/api/explicar", json=self.datos).status_code, 429)
                self.assertEqual(cliente.post("/api/extraer", content=b"txt", headers={"Content-Type": "text/plain"}).status_code, 200)
