from concurrent.futures import ThreadPoolExecutor
import os
from threading import Event
import unittest
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from backend.simiaccess.api import CuposPorIP, ErrorAPI, REINTENTO_OCUPADO_SEGUNDOS, crear_app
from backend.simiaccess.contratos import Explicacion
from backend.simiaccess.motor import InferenciaIncompleta, TiempoInferenciaAgotado
from backend.simiaccess.simplificador import ErrorSimplificacion


class ProteccionTests(unittest.TestCase):
    def cliente(self, variables=None):
        entorno = {"SIMIACCESS_MAX_REQUESTS_PER_MINUTE": "60", "SIMIACCESS_MAX_LLM_PER_HOUR": "60",
                   "SIMIACCESS_MAX_REQUESTS_PER_IP_PER_MINUTE": "30", "SIMIACCESS_TRUST_PROXY": "0",
                   "SIMIACCESS_REQUIRE_ORIGIN": "0", "SIMIACCESS_MAX_ACTIVE": "1"}
        with patch.dict(os.environ, {**entorno, **(variables or {})}):
            extractor = Mock()
            extractor.extraer.return_value = {"bloques": [{"id": "documento", "texto": "Texto"}], "avisos": []}
            proveedor = Mock()
            proveedor.proveedor = "Simulado"
            # El endpoint ahora examina cada sección además de serializarla.
            proveedor.explicar.return_value = Explicacion(secciones=[{
                "tipo": "resumen", "texto": "Texto", "fuente": {"bloque_id": "documento", "cita": "Texto"},
            }])
            self.motor = Mock()
            self.proveedor = proveedor
            cliente = TestClient(crear_app(extractor=extractor, motor=self.motor, simplificador=proveedor, precargar=False))
        self.addCleanup(cliente.close)
        return cliente, extractor

    def extraer(self, cliente, headers=None):
        return cliente.post("/api/extraer", content=b"Texto", headers={"Content-Type": "text/plain", **(headers or {})})

    def test_limite_por_ip_independiente_con_proxy_confiable(self):
        cliente, _ = self.cliente({"SIMIACCESS_MAX_REQUESTS_PER_IP_PER_MINUTE": "1", "SIMIACCESS_TRUST_PROXY": "1"})
        self.assertEqual(self.extraer(cliente, {"X-Forwarded-For": "192.0.2.1, 192.0.2.99"}).status_code, 200)
        fallo = self.extraer(cliente, {"X-Forwarded-For": "192.0.2.1, 192.0.2.98"})
        self.assertEqual(fallo.status_code, 429)
        self.assertEqual(fallo.json()["codigo"], "limite_solicitudes")
        self.assertEqual(fallo.json()["categoria"], "limite_solicitudes")
        self.assertGreater(int(fallo.headers["Retry-After"]), 0)
        self.assertEqual(self.extraer(cliente, {"X-Forwarded-For": "192.0.2.2"}).status_code, 200)

    def test_proxy_no_confiable_no_permite_rotar_ip(self):
        cliente, _ = self.cliente({"SIMIACCESS_MAX_REQUESTS_PER_IP_PER_MINUTE": "1"})
        self.assertEqual(self.extraer(cliente, {"X-Forwarded-For": "192.0.2.1"}).status_code, 200)
        self.assertEqual(self.extraer(cliente, {"X-Forwarded-For": "192.0.2.2"}).status_code, 429)

    def test_proxy_invalido_recurre_a_ip_directa(self):
        cliente, _ = self.cliente({"SIMIACCESS_MAX_REQUESTS_PER_IP_PER_MINUTE": "1", "SIMIACCESS_TRUST_PROXY": "1"})
        self.assertEqual(self.extraer(cliente, {"X-Forwarded-For": "invalida, 192.0.2.1"}).status_code, 200)
        self.assertEqual(self.extraer(cliente).status_code, 429)

    def test_origin_opcional_o_requerido_y_origen_prohibido(self):
        for requerido in ("0", "1"):
            cliente, _ = self.cliente({"SIMIACCESS_REQUIRE_ORIGIN": requerido, "SIMIACCESS_WEB_ORIGIN": "https://permitido.test"})
            self.assertEqual(self.extraer(cliente).status_code, 403 if requerido == "1" else 200)
            self.assertEqual(self.extraer(cliente, {"Origin": "https://permitido.test"}).status_code, 200)
            self.assertEqual(self.extraer(cliente, {"Origin": "https://prohibido.test"}).status_code, 403)
            self.assertEqual(cliente.get("/health").status_code, 200)

    def test_memoria_acotada_purga_y_ventana(self):
        cupos = CuposPorIP(2, max_entradas=2)
        with patch("backend.simiaccess.api.monotonic", return_value=0):
            cupos.tomar("uno")
            cupos.tomar("uno")
            with self.assertRaises(ErrorAPI):
                cupos.tomar("uno")
            cupos.tomar("dos")
            for numero in range(100):
                with self.assertRaises(ErrorAPI):
                    cupos.tomar(str(numero))
            self.assertEqual(len(cupos.entradas), 2)
            self.assertEqual(sum(map(len, cupos.entradas.values())), 3)
        with patch("backend.simiaccess.api.monotonic", return_value=60):
            cupos.tomar("nuevo")
            self.assertEqual(list(cupos.entradas), ["nuevo"])

    def test_segunda_solicitud_ocupada_y_liberacion_tras_fallo(self):
        cliente, extractor = self.cliente()
        inicio, terminar = Event(), Event()

        def bloquear(*_args):
            inicio.set()
            if not terminar.wait(5):
                raise AssertionError("La prueba no liberó al extractor")
            raise RuntimeError("detalle privado")

        extractor.extraer.side_effect = bloquear
        with ThreadPoolExecutor(max_workers=1) as pool:
            primera = pool.submit(self.extraer, cliente)
            try:
                self.assertTrue(inicio.wait(5))
                segunda = self.extraer(cliente)
                self.assertEqual(segunda.status_code, 429)
                self.assertEqual(segunda.json()["codigo"], "ocupado")
                self.assertEqual(segunda.json()["categoria"], "ocupado")
                self.assertEqual(segunda.headers["Retry-After"], str(REINTENTO_OCUPADO_SEGUNDOS))
            finally:
                terminar.set()
            self.assertEqual(primera.result(timeout=5).status_code, 500)
        extractor.extraer.side_effect = None
        self.assertEqual(self.extraer(cliente).status_code, 200)

    def test_limites_global_y_llm_tienen_categorias_y_retry_after(self):
        cliente, _ = self.cliente({"SIMIACCESS_MAX_REQUESTS_PER_MINUTE": "1"})
        self.assertEqual(self.extraer(cliente).status_code, 200)

        fallo = self.extraer(cliente)
        self.assertEqual(fallo.status_code, 429)
        self.assertEqual(fallo.json()["codigo"], "limite_uso")
        self.assertEqual(fallo.json()["categoria"], "limite_solicitudes")
        self.assertGreater(int(fallo.headers["Retry-After"]), 0)
        cliente, _ = self.cliente({"SIMIACCESS_MAX_LLM_PER_HOUR": "1"})
        datos = {"consentimiento": True, "bloques": [{"id": "documento", "texto": "Texto"}]}
        self.assertEqual(cliente.post("/api/explicar", json=datos).status_code, 200)
        fallo = cliente.post("/api/explicar", json=datos)
        self.assertEqual(fallo.status_code, 429)
        self.assertEqual(fallo.json()["codigo"], "limite_uso")
        self.assertEqual(fallo.json()["categoria"], "limite_ia")
        self.assertGreater(int(fallo.headers["Retry-After"]), 0)
        self.assertEqual(self.extraer(cliente).status_code, 200)

    def test_categorias_502_y_504_preservan_error_y_codigo(self):
        cliente, _ = self.cliente()
        for error, estado, codigo, categoria in [
            (TiempoInferenciaAgotado("Plazo agotado"), 504, "tiempo_inferencia", "tiempo_agotado"),
            (InferenciaIncompleta("Salida incompleta"), 502, "inferencia_incompleta", "modelo"),
        ]:
            with self.subTest(categoria=categoria):
                self.motor.traducir_secciones.side_effect = error
                respuesta = cliente.post("/api/traducir", json={"secciones": ["Texto."]})
                self.assertEqual(respuesta.status_code, estado)
                self.assertEqual(respuesta.json(), {"error": str(error), "codigo": codigo, "categoria": categoria})
                self.assertEqual(respuesta.headers["Cache-Control"], "no-store")
        self.proveedor.explicar.side_effect = ErrorSimplificacion("Proveedor no disponible")
        respuesta = cliente.post("/api/explicar", json={"consentimiento": True,
            "bloques": [{"id": "documento", "texto": "Texto."}]})
        self.assertEqual(respuesta.status_code, 502)
        self.assertEqual(respuesta.json(), {"error": "Proveedor no disponible",
            "codigo": "proveedor_no_disponible", "categoria": "servicio_externo"})
