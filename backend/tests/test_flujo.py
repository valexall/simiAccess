from io import BytesIO
import json
import os
import unittest
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from backend.simiaccess.api import crear_app
from backend.simiaccess.contratos import BloqueRevisado
from backend.simiaccess.documentos import MAX_DOCUMENT_BYTES
from backend.simiaccess.motor import TiempoInferenciaAgotado
from backend.simiaccess.simplificador import ErrorSimplificacion, Simplificador

ORIGEN = "http://127.0.0.1:5173"
TEXTO = "Hay un taller de huertos. Lleva tu DNI."
BORRADOR = {
    "secciones": [
        {"tipo": "resumen", "texto": "Hay un taller de huertos.", "fuente_id": "f1"},
        {"tipo": "paso", "texto": "Lleva tu DNI.", "fuente_id": "f1"},
    ]
}


def respuesta_proveedor(datos=BORRADOR, motivo="stop"):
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
        self.assertEqual(explicacion.json()["secciones"], [
            {"tipo": seccion["tipo"], "texto": seccion["texto"],
             "fuente": {"bloque_id": "documento", "cita": TEXTO}}
            for seccion in BORRADOR["secciones"]
        ])
        traducido = self.cliente.post("/api/traducir", json={
            "secciones": [seccion["texto"] for seccion in explicacion.json()["secciones"]]
        })
        self.assertEqual(traducido.status_code, 200)
        # La respuesta de traducción añade avisos; audio solo acepta secciones.
        # El DNI está en otra sección: no se presenta como una omisión del resumen.
        self.assertEqual(explicacion.json()["avisos"], [[], []])
        self.assertEqual(traducido.json()["avisos"], [[], []])
        audio = self.cliente.post("/api/audio", json={"secciones": traducido.json()["secciones"]})
        self.assertEqual(audio.status_code, 200)
        self.assertEqual(audio.headers["content-type"], "audio/wav")
        self.motor.sintetizar.assert_called_once_with("Tarpuy yachachikuy.\n\nDNIykita apay.")
        envio = self.proveedor.opener.open.call_args.args[0]
        self.assertEqual(envio.get_header("User-agent"), "SimiAccess/0.1")
        payload = json.loads(envio.data)
        self.assertEqual(json.loads(payload["messages"][1]["content"]), [{"id": "f1", "texto": TEXTO}])
        propiedades = payload["response_format"]["json_schema"]["schema"]["properties"]["secciones"]["items"]["properties"]
        self.assertEqual(propiedades["fuente_id"]["enum"], ["f1"])
        self.assertNotIn("cita", propiedades)

    def test_no_contacta_al_proveedor_sin_consentimiento(self):
        respuesta = self.cliente.post("/api/explicar", json={**self.datos, "consentimiento": False})
        self.assertEqual(respuesta.status_code, 403)
        self.proveedor.opener.open.assert_not_called()

    def test_rechaza_once_bloques_antes_de_contactar_al_proveedor(self):
        respuesta = self.cliente.post("/api/explicar", json={
            "consentimiento": True,
            "bloques": [{"id": f"documento-{numero}", "texto": TEXTO} for numero in range(1, 12)],
        })
        self.assertEqual(respuesta.status_code, 422)
        self.assertEqual(respuesta.json()["codigo"], "datos_invalidos")
        self.proveedor.opener.open.assert_not_called()

    def test_acepta_diez_bloques_y_rechaza_mas_de_veinte_mil_caracteres(self):
        # Mismos 20 000 caracteres y diez bloques; palabras divisibles para que
        # esta prueba mida el contrato. Una palabra de 2000 ya no puede generar
        # citas de <=320 sin partirla; su rechazo se comprueba por separado.
        bloques = [{"id": f"documento-{numero}", "texto": "a " * 999 + "aa"} for numero in range(1, 11)]
        # Un proveedor simulado basta para el límite superior válido.
        self.assertEqual(self.cliente.post("/api/explicar", json={
            "consentimiento": True, "bloques": bloques,
        }).status_code, 200)
        self.proveedor.opener.open.reset_mock()
        bloques[-1]["texto"] += "b"
        respuesta = self.cliente.post("/api/explicar", json={"consentimiento": True, "bloques": bloques})
        self.assertEqual(respuesta.status_code, 422)
        self.assertEqual(respuesta.json()["codigo"], "datos_invalidos")
        self.proveedor.opener.open.assert_not_called()

    def test_cita_indivisible_no_se_trunca_ni_contacta_proveedor(self):
        respuesta = self.cliente.post("/api/explicar", json={"consentimiento": True,
            "bloques": [{"id": "documento", "texto": "a" * 2000}]})
        self.assertEqual(respuesta.status_code, 422)
        self.assertEqual(respuesta.json()["codigo"], "contenido_invalido")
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

    def test_fuente_inexistente_o_proveedor_caido_permiten_reintentar(self):
        inventada = {"secciones": [{**BORRADOR["secciones"][0], "fuente_id": "f99"}]}
        self.proveedor.opener.open.side_effect = [OSError(), respuesta_proveedor(inventada), respuesta_proveedor()]
        for estado in (502, 502, 200):
            respuesta = self.cliente.post("/api/explicar", json=self.datos)
            self.assertEqual(respuesta.status_code, estado)

    def test_cita_literal_del_fragmento_seleccionado(self):
        aviso = "¡Inscripción gratuita!"
        detalle = "Plazo: 12/12/2026.\nCosto: S/ 1.250,50."
        borrador = {"secciones": [{
            "tipo": "resumen", "texto": "El costo es de 1 250 soles con 50 céntimos.", "fuente_id": "f3"
        }]}
        self.proveedor.opener.open.side_effect = [respuesta_proveedor(borrador)]
        pagina = "a" * 319 + "\n\n" + aviso
        resultado = self.proveedor.explicar([
            BloqueRevisado(id="pagina-1", texto=pagina),
            BloqueRevisado(id="pagina-2", texto=detalle),
        ])
        self.assertEqual(resultado.secciones[0].fuente.model_dump(), {"bloque_id": "pagina-2", "cita": detalle})
        payload = json.loads(self.proveedor.opener.open.call_args.args[0].data)
        self.assertEqual(json.loads(payload["messages"][1]["content"]), [
            {"id": "f1", "texto": "a" * 319}, {"id": "f2", "texto": aviso}, {"id": "f3", "texto": detalle}
        ])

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

    def test_tiempo_agotado_con_texto_corto_no_se_confunde_con_longitud(self):
        self.motor.traducir_secciones.side_effect = TiempoInferenciaAgotado("La traducción tardó demasiado.")
        respuesta = self.cliente.post("/api/traducir", json={"secciones": ["Hola."]})
        self.assertEqual(respuesta.status_code, 504)
        self.assertEqual(respuesta.json(), {"error": "La traducción tardó demasiado.",
                         "codigo": "tiempo_inferencia", "categoria": "tiempo_agotado"})

    def test_traduccion_fuera_de_limites_se_atribuye_al_modelo(self):
        self.motor.traducir_secciones.return_value = ["a" * 641]
        respuesta = self.cliente.post("/api/traducir", json={"secciones": ["Hola."]})
        self.assertEqual(respuesta.status_code, 502)
        self.assertEqual(respuesta.json()["codigo"], "inferencia_incompleta")

    def test_limite_llm_no_bloquea_extraccion(self):
        with patch.dict(os.environ, {"SIMIACCESS_MAX_LLM_PER_HOUR": "1"}):
            with TestClient(crear_app(simplificador=self.proveedor, motor=self.motor)) as cliente:
                self.assertEqual(cliente.post("/api/explicar", json=self.datos).status_code, 200)
                self.assertEqual(cliente.post("/api/explicar", json=self.datos).status_code, 429)
                self.assertEqual(cliente.post("/api/extraer", content=b"txt", headers={"Content-Type": "text/plain"}).status_code, 200)
