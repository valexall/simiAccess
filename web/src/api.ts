const base = (import.meta.env.VITE_API_URL || "http://127.0.0.1:8765").replace(/\/+$/, "");

export type Bloque = { id: string; etiqueta: string; texto: string };
export type Aviso = { nivel: "warning" | "info"; tipo: string; detalle: string };
export type RevisionDocumento = { fuente: Seccion["fuente"]; motivos: string[] };
export type Resultado<T> = { secciones: T[]; avisos: Aviso[][]; revision?: RevisionDocumento[] };

function leerAvisos(avisos: unknown, cantidad: number): Aviso[][] {
  return Array.from({ length: cantidad }, (_, i) => {
    const lista = Array.isArray(avisos) ? avisos[i] : undefined;
    return Array.isArray(lista) ? lista.filter((a): a is Aviso => a &&
      (a.nivel === "warning" || a.nivel === "info") && typeof a.tipo === "string" && typeof a.detalle === "string") : [];
  });
}
export type Seccion = {
  tipo: "resumen" | "dato" | "paso";
  texto: string;
  fuente: { bloque_id: string; cita: string };
};

export type Etapa = "extraer" | "explicar" | "traducir" | "audio";
type NotificarEspera = (mensaje: string | null) => void;
export class ErrorEtapa extends Error {
  constructor(public readonly etapa: Etapa, mensaje: string, public readonly codigo?: string,
    public readonly estado?: number) {
    super(mensaje);
    this.name = "ErrorEtapa";
  }
}

const MAX_INTENTOS = 3; // Incluye la solicitud inicial.
const MAX_ESPERA_MS = 5_000;
const MENSAJE_TIEMPO = "La operación tardó demasiado. Tu texto sigue aquí; puedes reintentar.";
const MENSAJES_ERROR: Record<string, string> = {
  ocupado: "La demo sigue atendiendo otra solicitud. Puedes reintentar en unos segundos.",
  limite_uso: "Se alcanzó el límite temporal de la demo. Espera e inténtalo más tarde.",
  limite_solicitudes: "Hiciste muchas solicitudes seguidas. Espera un minuto e inténtalo otra vez.",
  limite_ia: "Se alcanzó el límite de explicaciones por ahora. Inténtalo más tarde.",
  tiempo_inferencia: MENSAJE_TIEMPO,
  inferencia_incompleta: "El modelo no terminó el resultado. Tu texto sigue aquí; puedes reintentar.",
  proveedor_no_disponible: "El servicio de explicación no respondió. Tu texto sigue aquí; puedes reintentar.",
  servicio_no_disponible: "Una parte del servicio no está disponible. Inténtalo más tarde.",
};

function esperar(ms: number, signal: AbortSignal) {
  return new Promise<void>((resolve, reject) => {
    const cancelar = () => {
      clearTimeout(timer);
      signal.removeEventListener("abort", cancelar);
      reject(signal.reason);
    };
    const timer = setTimeout(() => {
      signal.removeEventListener("abort", cancelar);
      resolve();
    }, ms);
    signal.addEventListener("abort", cancelar, { once: true });
    if (signal.aborted) cancelar();
  });
}

function esperaReintento(valor: string | null, intento: number) {
  const segundos = valor !== null && /^\d+(?:\.\d+)?$/.test(valor.trim()) ? Number(valor) * 1000 : NaN;
  const cabecera = Number.isNaN(segundos) && valor ? Date.parse(valor) - Date.now() : segundos;
  return Math.min(MAX_ESPERA_MS, Math.max(1000 * 2 ** intento, Number.isFinite(cabecera) ? cabecera : 0));
}

async function solicitar(ruta: string, opciones: RequestInit, signal: AbortSignal, notificar?: NotificarEspera) {
  const etapa = ruta.split("/").pop() as Etapa;
  const tiempoEspera = ruta === "/api/traducir" || ruta === "/api/audio" ? 240_000 : 120_000;
  // El plazo cubre la solicitud completa y todos sus reintentos.
  const plazo = AbortSignal.any([signal, AbortSignal.timeout(tiempoEspera)]);
  try {
    for (let intento = 0; intento < MAX_INTENTOS; intento++) {
      plazo.throwIfAborted();
      const respuesta = await fetch(base + ruta, { ...opciones, cache: "no-store", signal: plazo });
      if (respuesta.ok) {
        // Esperar también al cuerpo permite clasificar un corte de red o plazo
        // durante la descarga del WAV, además de durante la espera inicial.
        const cuerpo = await respuesta.blob();
        return new Response(respuesta.status === 204 ? null : cuerpo, {
          status: respuesta.status, statusText: respuesta.statusText, headers: respuesta.headers,
        });
      }
      const datos = await respuesta.json().catch(() => null);
      plazo.throwIfAborted();
      const codigo = typeof datos?.codigo === "string" ? datos.codigo : undefined;
      const categoria = typeof datos?.categoria === "string" ? datos.categoria : undefined;
      if (respuesta.status === 429 && codigo === "ocupado" && intento < MAX_INTENTOS - 1) {
        notificar?.("La demo está atendiendo otra solicitud. Reintentando…");
        await esperar(esperaReintento(respuesta.headers.get("Retry-After"), intento), plazo);
        continue;
      }
      // Conserva las categorías de los cambios locales para los mensajes, pero
      // solo el código explícito ocupado autoriza un reintento automático.
      const mensaje = (categoria && MENSAJES_ERROR[categoria]) || (codigo && MENSAJES_ERROR[codigo]) ||
        (codigo || categoria ? (respuesta.status === 504 ? MENSAJE_TIEMPO : respuesta.status === 502 ?
          "El servicio no respondió bien. Tu texto sigue aquí; puedes reintentar." : undefined) : undefined) ||
        (typeof datos?.error === "string" ? datos.error : "La etapa no pudo completarse. Intenta de nuevo.");
      throw new ErrorEtapa(etapa, mensaje, codigo, respuesta.status);
    }
    throw new ErrorEtapa(etapa, MENSAJES_ERROR.ocupado, "ocupado", 429);
  } catch (error) {
    if (signal.aborted) throw error;
    if (error instanceof ErrorEtapa) throw error;
    if (plazo.reason?.name === "TimeoutError" || (error instanceof DOMException && error.name === "TimeoutError")) {
      throw new ErrorEtapa(etapa, MENSAJE_TIEMPO, "tiempo_cliente");
    }
    throw new ErrorEtapa(etapa, "No se pudo contactar a SimiAccess. Comprueba tu conexión e intenta de nuevo.", "red");
  } finally {
    notificar?.(null);
  }
}

function enviarJson(ruta: string, datos: unknown, signal: AbortSignal, notificar?: NotificarEspera) {
  return solicitar(ruta, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(datos),
  }, signal, notificar);
}

export async function salud(signal: AbortSignal): Promise<{ proveedor: string; llm_configurado: boolean }> {
  return (await solicitar("/health", {}, signal)).json();
}

export async function extraer(archivo: File, tipo: string, signal: AbortSignal, notificar?: NotificarEspera): Promise<{ bloques: Bloque[]; avisos: string[] }> {
  return (await solicitar("/api/extraer", {
    method: "POST", headers: { "Content-Type": tipo }, body: archivo,
  }, signal, notificar)).json();
}

export async function explicar(bloques: Bloque[], signal: AbortSignal, notificar?: NotificarEspera): Promise<Resultado<Seccion>> {
  const resultado = await (await enviarJson("/api/explicar", {
    consentimiento: true,
    bloques: bloques.map(({ id, texto }) => ({ id, texto })),
  }, signal, notificar)).json();
  const revision: RevisionDocumento[] = Array.isArray(resultado.revision) ? resultado.revision.filter(
    (r: RevisionDocumento) => r && typeof r.fuente?.bloque_id === "string" && typeof r.fuente.cita === "string"
      && Array.isArray(r.motivos) && r.motivos.length > 0 && r.motivos.every(m => typeof m === "string"),
  ) : [];
  return { secciones: resultado.secciones, avisos: leerAvisos(resultado.avisos, resultado.secciones.length), revision };
}

export async function traducir(secciones: Seccion[], signal: AbortSignal, notificar?: NotificarEspera): Promise<Resultado<string>> {
  const resultado = await (await enviarJson("/api/traducir", {
    secciones: secciones.map(({ texto }) => texto),
  }, signal, notificar)).json();
  if (!Array.isArray(resultado.secciones) || resultado.secciones.length !== secciones.length
      || resultado.secciones.some((texto: unknown) => typeof texto !== "string" || !texto.trim())) {
    throw new Error("La traducción llegó incompleta. Intenta de nuevo.");
  }
  return { secciones: resultado.secciones, avisos: leerAvisos(resultado.avisos, resultado.secciones.length) };
}

export async function generarAudio(secciones: string[], signal: AbortSignal, notificar?: NotificarEspera): Promise<Blob> {
  const audio = await (await enviarJson("/api/audio", { secciones }, signal, notificar)).blob();
  if (!audio.size || audio.type !== "audio/wav") throw new Error("No se recibió un audio WAV válido.");
  return audio;
}
