"""Medición local manual. Ejecutar desde la raíz: py -m backend.scripts.medir_tiempos.

No se importa ni se ejecuta ningún modelo al importar este módulo o pedir --help.
"""

import argparse
from contextlib import redirect_stdout, redirect_stderr
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
from time import perf_counter

RAIZ = Path(__file__).resolve().parents[2]
DOCUMENTO = RAIZ / "web/public/convocatoria-ejemplo.txt"
SALIDA = RAIZ / ".cache/mediciones.json"


def resumir(muestras):
    """Frío es la primera muestra; caliente contiene solo las posteriores."""
    if not muestras:
        return {"frio_s": None, "caliente_media_s": None, "caliente_min_s": None,
                "caliente_max_s": None, "repeticiones_calientes": 0}
    calientes = [muestra["segundos"] for muestra in muestras[1:]]
    return {"frio_s": muestras[0]["segundos"],
            "caliente_media_s": statistics.mean(calientes) if calientes else None,
            "caliente_min_s": min(calientes) if calientes else None,
            "caliente_max_s": max(calientes) if calientes else None,
            "repeticiones_calientes": len(calientes)}


def formatear_tabla(resultados):
    filas = [["Backend", "Etapa", "Frío (s)", "Caliente media (s)", "N caliente", "WAV bytes", "Pico proceso bytes"]]
    numero = lambda valor: "—" if valor is None else f"{valor:.2f}"
    for resultado in resultados:
        for etapa, muestras in resultado["etapas"].items():
            resumen = resumir(muestras)
            filas.append([resultado["backend"], etapa, numero(resumen["frio_s"]),
                          numero(resumen["caliente_media_s"]), str(resumen["repeticiones_calientes"]),
                          str(max((m.get("wav_bytes", 0) for m in muestras), default=0)),
                          str(max((m.get("pico_proceso_bytes") or 0 for m in muestras), default=0))
                          if any(m.get("pico_proceso_bytes") is not None for m in muestras) else "—"])
    anchos = [max(len(fila[i]) for fila in filas) for i in range(len(filas[0]))]
    return "\n".join(" | ".join(celda.ljust(ancho) for celda, ancho in zip(fila, anchos)).rstrip() for fila in filas)


def memoria_pico():
    """Máximo RSS acumulado del proceso, no incremento atribuible a una etapa."""
    try:
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes

            class Contadores(ctypes.Structure):
                _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + [
                    (nombre, ctypes.c_size_t) for nombre in (
                        "PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage",
                        "QuotaPagedPoolUsage", "QuotaPeakNonPagedPoolUsage", "QuotaNonPagedPoolUsage",
                        "PagefileUsage", "PeakPagefileUsage")]

            contadores = Contadores()
            contadores.cb = ctypes.sizeof(contadores)
            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel.GetCurrentProcess.restype = wintypes.HANDLE
            funcion = ctypes.WinDLL("psapi").GetProcessMemoryInfo
            funcion.argtypes = [wintypes.HANDLE, ctypes.POINTER(Contadores), wintypes.DWORD]
            if funcion(kernel.GetCurrentProcess(), ctypes.byref(contadores), contadores.cb):
                return contadores.PeakWorkingSetSize
            return None
        import resource
        pico = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return int(pico if sys.platform == "darwin" else pico * 1024)
    except (ImportError, OSError, AttributeError):
        return None


def medir_backend(backend, repeticiones, con_explicacion):
    # Las importaciones pesadas se mantienen exclusivamente en el trabajador.
    from backend.simiaccess.contratos import BloqueRevisado
    from backend.simiaccess.motor import Motor
    from backend.simiaccess.simplificador import Simplificador

    motor = Motor()
    proveedor = Simplificador() if con_explicacion else None
    texto = DOCUMENTO.read_text(encoding="utf-8")
    resultado = {"backend": backend, "entrada_traduccion": "explicacion" if proveedor else "documento_original",
                 "configuracion": {"beams": motor.beams, "hilos": motor.hilos, "dispositivo": motor.dispositivo,
                                    "python": sys.version.split()[0], "plataforma": sys.platform},
                 "etapas": {"explicacion": [], "traduccion": [], "audio": []}, "errores": []}
    for repeticion in range(repeticiones + 1):
        secciones = [texto]
        etapa = "explicacion"
        try:
            if proveedor:
                inicio = perf_counter()
                explicacion = proveedor.explicar([BloqueRevisado(id="documento", texto=texto)])
                resultado["etapas"][etapa].append({"segundos": perf_counter() - inicio,
                    "pico_proceso_bytes": memoria_pico()})
                secciones = [seccion.texto for seccion in explicacion.secciones]
            etapa = "traduccion"
            inicio = perf_counter()
            traducidas = motor.traducir_secciones(secciones)
            resultado["etapas"][etapa].append({"segundos": perf_counter() - inicio,
                "pico_proceso_bytes": memoria_pico(), "caracteres_entrada": sum(map(len, secciones)),
                "caracteres_salida": sum(map(len, traducidas))})
            etapa = "audio"
            inicio = perf_counter()
            wav = motor.sintetizar("\n\n".join(traducidas))
            resultado["etapas"][etapa].append({"segundos": perf_counter() - inicio,
                "wav_bytes": len(wav), "pico_proceso_bytes": memoria_pico()})
            del wav
        except Exception as error:
            # Nunca serializar mensajes de excepción ni texto de entrada/salida.
            resultado["errores"].append({"etapa": etapa, "repeticion": repeticion,
                                        "clase": type(error).__name__})
            break
    return resultado


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeticiones", type=int, default=2, help="Repeticiones calientes además de la primera fría")
    parser.add_argument("--backends", nargs="+", choices=["torch", "ct2"], default=["torch", "ct2"])
    parser.add_argument("--con-explicacion", action="store_true", help="Permite enviar el ejemplo público al proveedor configurado")
    parser.add_argument("--permitir-descargas", action="store_true", help="Pide permiso para descargar pesos que falten")
    parser.add_argument("--trabajador", choices=["torch", "ct2"], help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.repeticiones < 0:
        parser.error("--repeticiones no puede ser negativo")
    if args.trabajador:
        if os.getenv("SIMIACCESS_MEDICION_AUTORIZADA") != "1":
            parser.error("--trabajador es interno; inicia el script sin ese parámetro para confirmar la medición")
        # Evita que librerías externas impriman documento, traducción o mensajes privados.
        with open(os.devnull, "w") as silencio, redirect_stdout(silencio), redirect_stderr(silencio):
            try:
                resultado = medir_backend(args.trabajador, args.repeticiones, args.con_explicacion)
            except Exception as error:
                resultado = {"backend": args.trabajador, "etapas": {}, "errores": [{"clase": type(error).__name__}]}
        print(json.dumps(resultado))
        return
    ignorado = subprocess.run(["git", "check-ignore", "--quiet", str(SALIDA)], cwd=RAIZ).returncode == 0
    if not ignorado:
        parser.error(".cache/mediciones.json no está ignorado por git; no se ejecutará la medición")
    backends = list(dict.fromkeys(args.backends))
    if "ct2" in backends and not os.getenv("SIMIACCESS_CT2_MODEL_DIR", "").strip():
        print("CT2 omitido: SIMIACCESS_CT2_MODEL_DIR no está configurado.")
        backends.remove("ct2")
    if not backends:
        return
    print("Medición LOCAL: puede consumir varios GiB y tardar varios minutos. No convierte modelos.")
    print("Descargas de modelos: " + ("se solicitará autorización" if args.permitir_descargas else "deshabilitadas; solo archivos locales"))
    permitir = False
    if args.permitir_descargas:
        permitir = input("¿Autorizas descargar los pesos que falten? [s/N] ").strip().lower() == "s"
        if not permitir:
            print("Se continúa sin descargas.")
    con_explicacion = args.con_explicacion and bool(os.getenv("SIMIACCESS_LLM_API_KEY", "").strip())
    if not con_explicacion:
        print("Explicación omitida: se traducirá el documento original (no una explicación).")
    else:
        print("Se enviará únicamente el ejemplo público al proveedor configurado; puede tener costo.")
    if input("¿El equipo permite iniciar esta medición? [s/N] ").strip().lower() != "s":
        print("Medición cancelada; no se escribieron resultados.")
        return
    resultados = []
    for backend in backends:
        entorno = {**os.environ, "SIMIACCESS_TRANSLATION_BACKEND": backend,
                   "SIMIACCESS_MEDICION_AUTORIZADA": "1",
                   "HF_HUB_OFFLINE": "0" if permitir else "1", "TRANSFORMERS_OFFLINE": "0" if permitir else "1"}
        comando = [sys.executable, "-m", "backend.scripts.medir_tiempos", "--trabajador", backend,
                   "--repeticiones", str(args.repeticiones)]
        if con_explicacion:
            comando.append("--con-explicacion")
        proceso = subprocess.run(comando, cwd=RAIZ, env=entorno, capture_output=True, text=True)
        try:
            resultado = json.loads(proceso.stdout)
        except (ValueError, TypeError):
            resultado = {"backend": backend, "etapas": {}, "errores": [{"clase": "TrabajadorSinResultado"}]}
        resultados.append(resultado)
        for error in resultado.get("errores", []):
            print(f"{backend}: etapa={error.get('etapa', 'inicio')} clase={error['clase']}")
    datos = {"documento": DOCUMENTO.name, "repeticiones_calientes_solicitadas": args.repeticiones,
             "memoria": "Pico RSS acumulado del proceso; no incremento por etapa. null si no disponible.",
             "frio": "Primera ejecución en proceso nuevo por backend; incluye carga, no vacía caché del SO.",
             "resultados": resultados}
    SALIDA.parent.mkdir(parents=True, exist_ok=True)
    SALIDA.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")
    print(formatear_tabla(resultados))
    print("Resultado: .cache/mediciones.json")


if __name__ == "__main__":
    main()
