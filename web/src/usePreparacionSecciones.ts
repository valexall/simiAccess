import { useEffect, useRef, useState } from "react";
import * as api from "./api";
import type { Aviso, Seccion } from "./api";

type Etapa = "traducir" | "audio";
type Parte = {
  estado: "en espera" | "traduciendo" | "texto listo" | "generando audio" | "listo" | "error";
  texto?: string;
  avisos?: Aviso[];
  audio?: Blob;
  error?: { etapa: Etapa; mensaje: string };
};
type Objetivo = { indice: number; conAudio: boolean };

/** Una sola solicitud activa; la selección tiene prioridad entre etapas.
 * Navegar no cancela inferencias que el servidor podría seguir ejecutando. */
export function usePreparacionSecciones(secciones: Seccion[]) {
  const [partes, setPartes] = useState<Parte[]>(() => secciones.map(() => ({ estado: "en espera" })));
  const datos = useRef(partes);
  const [solicitud, setSolicitud] = useState<Objetivo | null>(null);
  const [trabajo, setTrabajo] = useState<{ indice: number; etapa: Etapa } | null>(null);
  const [espera, setEspera] = useState<{ indice: number; mensaje: string } | null>(null);
  const prioridad = useRef<Objetivo | null>(null);
  const anticipada = useRef<Objetivo | null>(null);
  const seleccionado = useRef(0);
  const ejecutando = useRef(false);
  const controlador = useRef<AbortController | null>(null);
  const montado = useRef(true);

  function cambiar(i: number, cambios: Partial<Parte>) {
    datos.current = datos.current.map((parte, n) => {
      const nueva = n === i ? { ...parte, ...cambios } : parte;
      // Conservar audio anterior, actual y siguiente; mantener todos los textos.
      return Math.abs(n - seleccionado.current) > 1 && nueva.audio
        ? { ...nueva, audio: undefined, estado: "texto listo" } : nueva;
    });
    setPartes(datos.current);
  }

  function retirar(objetivo: Objetivo) {
    if (prioridad.current === objetivo) {
      prioridad.current = null;
      setSolicitud(null);
    }
    if (anticipada.current === objetivo) anticipada.current = null;
  }

  async function procesar() {
    if (ejecutando.current || !montado.current) return;
    ejecutando.current = true;
    try {
      while (montado.current) {
        const objetivo = prioridad.current ?? anticipada.current;
        if (!objetivo) break;
        const i = objetivo.indice;
        const parte = datos.current[i];
        if (parte.error || (parte.texto && (!objetivo.conAudio || parte.audio))) {
          retirar(objetivo);
          continue;
        }
        const etapa: Etapa = parte.texto ? "audio" : "traducir";
        const operacion = new AbortController();
        controlador.current = operacion;
        const vigente = () => montado.current && controlador.current === operacion;
        cambiar(i, { estado: etapa === "traducir" ? "traduciendo" : "generando audio" });
        setTrabajo({ indice: i, etapa });
        const notificar = (mensaje: string | null) => {
          if (vigente()) setEspera(mensaje ? { indice: i, mensaje } : null);
        };
        try {
          if (etapa === "traducir") {
            const respuesta = await api.traducir([secciones[i]], operacion.signal, notificar);
            operacion.signal.throwIfAborted();
            if (!vigente()) return;
            cambiar(i, { texto: respuesta.secciones[0], avisos: respuesta.avisos[0], estado: "texto listo" });
          } else {
            const audio = await api.generarAudio([parte.texto!], operacion.signal, notificar);
            operacion.signal.throwIfAborted();
            if (!vigente()) return;
            cambiar(i, { audio, estado: "listo" });
          }
        } catch (error) {
          if (!vigente()) return;
          cambiar(i, { estado: "error", error: { etapa, mensaje: operacion.signal.aborted
            ? "Se canceló la espera. Puedes reintentar cuando quieras."
            : error instanceof Error ? error.message : "No se pudo preparar esta sección. Puedes reintentar." } });
        } finally {
          if (vigente()) {
            controlador.current = null;
            setTrabajo(null);
            setEspera(null);
          }
        }
        // Elegir la prioridad después de CADA solicitud, antes de generar más audio.
      }
    } finally {
      ejecutando.current = false;
    }
  }

  function despertar() {
    queueMicrotask(() => { if (montado.current) void procesar(); });
  }

  function preparar(indice: number, conAudio: boolean, reintentar = false) {
    seleccionado.current = indice;
    anticipada.current = null;
    cambiar(indice, reintentar ? { error: undefined, estado: datos.current[indice].texto ? "texto listo" : "en espera" } : {});
    prioridad.current = { indice, conAudio };
    setSolicitud(prioridad.current);
    despertar();
  }

  function precargar(indice: number | null) {
    anticipada.current = indice !== null && indice < secciones.length
      ? { indice, conAudio: true } : null;
    despertar();
  }

  function falloAudio(indice: number) {
    cambiar(indice, { estado: "error", audio: undefined,
      error: { etapa: "audio", mensaje: "No se pudo reproducir el audio. Puedes reintentar esta sección." } });
  }

  useEffect(() => {
    montado.current = true;
    return () => {
      montado.current = false;
      controlador.current?.abort();
    };
  }, []);

  return { partes, solicitud, trabajo, espera, preparar, precargar, falloAudio,
    cancelar: () => controlador.current?.abort() };
}
