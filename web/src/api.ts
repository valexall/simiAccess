const base = (import.meta.env.VITE_API_URL || "http://127.0.0.1:8765").replace(/\/+$/, "");

export type Bloque = { id: string; etiqueta: string; texto: string };
export type Seccion = {
  tipo: "resumen" | "dato" | "paso";
  texto: string;
  fuente: { bloque_id: string; cita: string };
};

async function solicitar(ruta: string, opciones: RequestInit, signal: AbortSignal) {
  let respuesta: Response;
  try {
    respuesta = await fetch(base + ruta, {
      ...opciones,
      cache: "no-store",
      signal: AbortSignal.any([signal, AbortSignal.timeout(120_000)]),
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "TimeoutError") {
      throw new Error("La etapa tardó demasiado. Intenta de nuevo.");
    }
    if (signal.aborted) throw error;
    throw new Error("No se pudo contactar a SimiAccess. Comprueba tu conexión e intenta de nuevo.");
  }
  if (!respuesta.ok) {
    const datos = await respuesta.json().catch(() => null);
    throw new Error(typeof datos?.error === "string" ? datos.error : "La etapa no pudo completarse. Intenta de nuevo.");
  }
  return respuesta;
}

function enviarJson(ruta: string, datos: unknown, signal: AbortSignal) {
  return solicitar(ruta, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(datos),
  }, signal);
}

export async function salud(signal: AbortSignal): Promise<{ proveedor: string; llm_configurado: boolean }> {
  return (await solicitar("/health", {}, signal)).json();
}

export async function extraer(archivo: File, tipo: string, signal: AbortSignal): Promise<{ bloques: Bloque[]; avisos: string[] }> {
  return (await solicitar("/api/extraer", {
    method: "POST", headers: { "Content-Type": tipo }, body: archivo,
  }, signal)).json();
}

export async function explicar(bloques: Bloque[], signal: AbortSignal): Promise<Seccion[]> {
  const resultado = await (await enviarJson("/api/explicar", {
    consentimiento: true,
    bloques: bloques.map(({ id, texto }) => ({ id, texto })),
  }, signal)).json();
  return resultado.secciones;
}

export async function traducir(secciones: Seccion[], signal: AbortSignal): Promise<string[]> {
  const resultado = await (await enviarJson("/api/traducir", {
    secciones: secciones.map(({ texto }) => texto),
  }, signal)).json();
  if (!Array.isArray(resultado.secciones) || resultado.secciones.length !== secciones.length
      || resultado.secciones.some((texto: unknown) => typeof texto !== "string" || !texto.trim())) {
    throw new Error("La traducción llegó incompleta. Intenta de nuevo.");
  }
  return resultado.secciones;
}

export async function generarAudio(secciones: string[], signal: AbortSignal): Promise<Blob> {
  const audio = await (await enviarJson("/api/audio", { secciones }, signal)).blob();
  if (!audio.size || audio.type !== "audio/wav") throw new Error("No se recibió un audio WAV válido.");
  return audio;
}
