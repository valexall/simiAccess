"""API web de extracción, explicación, traducción y voz de SimiAccess."""

from collections import deque
from contextlib import asynccontextmanager
import logging
import os
from threading import Lock, BoundedSemaphore
from time import monotonic
from typing import TypeVar

from anyio import fail_after
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect

from .contratos import SolicitudAudio, SolicitudExplicacion, SolicitudTraduccion
from .documentos import (
    FORMATOS,
    MAX_DOCUMENT_BYTES,
    DocumentError,
    DocumentTooLargeError,
    ExtractorDocumentos,
    OCRNoDisponible,
    UnsupportedDocumentError,
)
from .motor import EntradaNoProcesable, InferenciaIncompleta, Motor, TiempoInferenciaAgotado
from .normalizador import NormalizadorNoConfigurado
from .simplificador import ErrorSimplificacion, Simplificador, SimplificadorNoConfigurado

MAX_JSON_BYTES = 128 * 1024
log = logging.getLogger("uvicorn.error")
Esquema = TypeVar("Esquema", bound=BaseModel)


class ErrorAPI(Exception):
    def __init__(self, estado, mensaje, codigo, headers=None):
        super().__init__(mensaje)
        self.estado = estado
        self.codigo = codigo
        self.headers = {"Cache-Control": "no-store", **(headers or {})}


class Cupo:
    """Ventana móvil sin almacenar el documento ni la identidad de la persona."""

    def __init__(self, limite: int, ventana: int):
        if limite < 1:
            raise ValueError("Los límites de solicitudes deben ser positivos.")
        self.limite = limite
        self.ventana = ventana
        self.usos: deque[float] = deque()
        self.lock = Lock()

    def tomar(self):
        with self.lock:
            ahora = monotonic()
            while self.usos and ahora - self.usos[0] >= self.ventana:
                self.usos.popleft()
            if len(self.usos) >= self.limite:
                espera = max(1, int(self.ventana - (ahora - self.usos[0])) + 1)
                raise ErrorAPI(
                    429,
                    "Se alcanzó el límite temporal de la demo. Intenta más tarde.",
                    "limite_uso",
                    {"Retry-After": str(espera)},
                )
            self.usos.append(ahora)


async def leer_cuerpo(request: Request, limite: int) -> bytes:
    longitud = request.headers.get("content-length")
    if longitud is not None:
        if not longitud.isascii() or not longitud.isdecimal() or len(longitud) > 16:
            raise ErrorAPI(400, "El tamaño de la solicitud no es válido.", "carga_invalida")
        if int(longitud) > limite:
            raise ErrorAPI(413, "La carga supera el límite permitido.", "limite_tamano")

    datos = bytearray()
    try:
        with fail_after(35):
            async for bloque in request.stream():
                if len(datos) + len(bloque) > limite:
                    raise ErrorAPI(413, "La carga supera el límite permitido.", "limite_tamano")
                datos.extend(bloque)
    except TimeoutError as error:
        raise ErrorAPI(408, "La carga tardó demasiado. Intenta de nuevo.", "carga_lenta") from error
    except ClientDisconnect as error:
        raise ErrorAPI(400, "La carga se interrumpió.", "carga_invalida") from error

    if longitud is not None and len(datos) != int(longitud):
        raise ErrorAPI(400, "La carga quedó incompleta.", "carga_invalida")
    return bytes(datos)


def tipo_de(request: Request):
    return request.headers.get("content-type", "").partition(";")[0].strip().lower()


async def leer_json(request: Request, esquema: type[Esquema]) -> Esquema:
    if tipo_de(request) != "application/json":
        raise ErrorAPI(415, "Envía los datos como JSON.", "formato_invalido")
    contenido = await leer_cuerpo(request, MAX_JSON_BYTES)
    try:
        return esquema.model_validate_json(contenido)
    except ValidationError as error:
        raise ErrorAPI(422, "Revisa que el texto esté completo y dentro de los límites.", "datos_invalidos") from error


def crear_app(*, extractor=None, motor=None, simplificador=None, precargar=None):
    extractor = extractor if extractor is not None else ExtractorDocumentos()
    motor = motor if motor is not None else Motor()
    simplificador = simplificador if simplificador is not None else Simplificador()
    if precargar is None:
        precargar = os.getenv("SIMIACCESS_PRELOAD_MODELS", "0") == "1"

    origenes = set(
        os.getenv("SIMIACCESS_WEB_ORIGIN", "http://localhost:5173 http://127.0.0.1:5173").split()
    )
    max_activos = int(os.getenv("SIMIACCESS_MAX_ACTIVE", "1"))
    if max_activos < 1:
        raise ValueError("SIMIACCESS_MAX_ACTIVE debe ser positivo.")
    activos = BoundedSemaphore(max_activos)
    cupo_general = Cupo(int(os.getenv("SIMIACCESS_MAX_REQUESTS_PER_MINUTE", "60")), 60)
    cupo_llm = Cupo(int(os.getenv("SIMIACCESS_MAX_LLM_PER_HOUR", "60")), 3600)

    @asynccontextmanager
    async def ciclo(_app):
        if precargar:
            await run_in_threadpool(extractor.comprobar_ocr)
            await run_in_threadpool(motor.precargar)
        yield

    app = FastAPI(title="SimiAccess", lifespan=ciclo, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=sorted(origenes),
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
        expose_headers=["Retry-After"],
    )

    @app.exception_handler(ErrorAPI)
    async def error_api(_request, error):
        return JSONResponse(
            {"error": str(error), "codigo": error.codigo},
            status_code=error.estado,
            headers=error.headers,
        )

    @asynccontextmanager
    async def etapa(request, nombre):
        origen = request.headers.get("origin")
        if origen and origen not in origenes:
            raise ErrorAPI(403, "Origen no autorizado.", "origen_no_autorizado")
        cupo_general.tomar()
        if not activos.acquire(blocking=False):
            raise ErrorAPI(429, "La demo está atendiendo otra solicitud. Intenta en unos segundos.", "ocupado")
        inicio = monotonic()
        resultado = "ok"
        try:
            yield
        except ErrorAPI as error:
            resultado = error.codigo
            raise
        except (DocumentTooLargeError, UnsupportedDocumentError) as error:
            resultado = "archivo_invalido"
            estado = 413 if isinstance(error, DocumentTooLargeError) else 415
            raise ErrorAPI(estado, str(error), resultado) from error
        except (DocumentError, EntradaNoProcesable) as error:
            resultado = "contenido_invalido"
            raise ErrorAPI(422, str(error), resultado) from error
        except TiempoInferenciaAgotado as error:
            resultado = "tiempo_inferencia"
            raise ErrorAPI(504, str(error), resultado) from error
        except InferenciaIncompleta as error:
            resultado = "inferencia_incompleta"
            raise ErrorAPI(502, str(error), resultado) from error
        except (OCRNoDisponible, SimplificadorNoConfigurado, NormalizadorNoConfigurado) as error:
            resultado = "servicio_no_disponible"
            raise ErrorAPI(503, str(error), resultado) from error
        except ErrorSimplificacion as error:
            resultado = "proveedor_no_disponible"
            raise ErrorAPI(502, str(error), resultado) from error
        except Exception as error:
            resultado = "error_interno"
            log.error("SimiAccess etapa=%s clase=%s", nombre, type(error).__name__)
            raise ErrorAPI(500, "La etapa no pudo completarse. Puedes reintentar.", resultado) from error
        finally:
            activos.release()
            log.info("SimiAccess etapa=%s resultado=%s ms=%d", nombre, resultado, (monotonic() - inicio) * 1000)

    @app.get("/health")
    async def salud():
        try:
            simplificador.comprobar_configuracion()
            configurado = True
        except SimplificadorNoConfigurado:
            configurado = False
        return JSONResponse(
            {"estado": "ok", "proveedor": simplificador.proveedor, "llm_configurado": configurado},
            headers={"Cache-Control": "no-store"},
        )

    @app.post("/api/extraer")
    async def extraer(request: Request):
        async with etapa(request, "extraer"):
            tipo = tipo_de(request)
            if tipo not in FORMATOS:
                raise ErrorAPI(415, "Usa PDF, JPG, PNG, DOCX o TXT.", "formato_invalido")
            documento = await leer_cuerpo(request, MAX_DOCUMENT_BYTES)
            resultado = await run_in_threadpool(extractor.extraer, documento, tipo)
            return JSONResponse(resultado, headers={"Cache-Control": "no-store"})

    @app.post("/api/explicar")
    async def explicar(request: Request):
        async with etapa(request, "explicar"):
            datos = await leer_json(request, SolicitudExplicacion)
            if not datos.consentimiento:
                raise ErrorAPI(403, "Confirma el envío del texto revisado.", "consentimiento_requerido")
            simplificador.comprobar_configuracion()
            cupo_llm.tomar()
            resultado = await run_in_threadpool(simplificador.explicar, datos.bloques)
            return JSONResponse(resultado.model_dump(), headers={"Cache-Control": "no-store"})

    @app.post("/api/traducir")
    async def traducir(request: Request):
        async with etapa(request, "traducir"):
            datos = await leer_json(request, SolicitudTraduccion)
            secciones = await run_in_threadpool(motor.traducir_secciones, datos.secciones)
            try:
                SolicitudAudio(secciones=secciones)
            except ValidationError as error:
                raise InferenciaIncompleta("El modelo devolvió una traducción fuera de los límites esperados.") from error
            return JSONResponse({"secciones": secciones}, headers={"Cache-Control": "no-store"})

    @app.post("/api/audio")
    async def audio(request: Request):
        async with etapa(request, "audio"):
            datos = await leer_json(request, SolicitudAudio)
            resultado = await run_in_threadpool(motor.sintetizar, "\n\n".join(datos.secciones))
            return Response(resultado, media_type="audio/wav", headers={"Cache-Control": "no-store"})

    return app


app = crear_app()

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        app,
        host=os.getenv("HOST", "127.0.0.1"),
        port=int(os.getenv("PORT", "8765")),
        proxy_headers=False,
        access_log=False,
    )
