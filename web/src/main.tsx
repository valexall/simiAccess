import { StrictMode, useEffect, useRef, useState } from "react";
import type { DragEvent } from "react";
import { createRoot } from "react-dom/client";
import {
  AudioLines, Check, ChevronDown, CircleAlert, CloudUpload, Download, FileText,
  Headphones, Languages, LoaderCircle, LockKeyhole, RotateCcw, Volume2,
} from "lucide-react";
import "@fontsource-variable/dm-sans";
import "@fontsource-variable/fraunces";
import * as api from "./api";
import type { Bloque, Seccion } from "./api";
import "./styles.css";

const LIMITE_ARCHIVO = 10 * 1024 * 1024;
const LIMITE_TEXTO = 20_000;
const TIPOS: Readonly<Record<string, string>> = {
  pdf: "application/pdf",
  jpg: "image/jpeg",
  jpeg: "image/jpeg",
  png: "image/png",
  docx: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  txt: "text/plain",
};
const MENSAJES = {
  extraer: "Extrayendo el texto…",
  explicar: "Encontrando lo más importante…",
  traducir: "Traduciendo al quechua chanka…",
  audio: "Preparando la voz…",
};
const ONDA = [12, 16, 22, 16, 35, 51, 66, 43, 27, 64, 89, 116, 76, 55, 96, 134, 105, 64, 47, 84, 115, 75, 52, 31, 54, 76, 44, 22, 37, 64, 42, 23, 13];
type Etapa = keyof typeof MENSAJES;

function App() {
  const [archivo, setArchivo] = useState<File | null>(null);
  const [bloques, setBloques] = useState<Bloque[]>([]);
  const [avisos, setAvisos] = useState<string[]>([]);
  const [consentimiento, setConsentimiento] = useState(false);
  const [proveedor, setProveedor] = useState("el proveedor de IA");
  const [secciones, setSecciones] = useState<Seccion[]>([]);
  const [traduccion, setTraduccion] = useState<string[]>([]);
  const [audio, setAudio] = useState<Blob | null>(null);
  const [audioUrl, setAudioUrl] = useState("");
  const [etapa, setEtapa] = useState<Etapa | null>(null);
  const [error, setError] = useState<{ etapa: Etapa; mensaje: string } | null>(null);
  const [arrastrando, setArrastrando] = useState(false);
  const operacion = useRef<AbortController | null>(null);
  const reproductor = useRef<HTMLAudioElement>(null);
  const tituloRevision = useRef<HTMLHeadingElement>(null);
  const tituloResultado = useRef<HTMLHeadingElement>(null);
  const caracteres = bloques.reduce((total, bloque) => total + [...bloque.texto].length, 0);
  const ocupado = etapa !== null;
  const enQuechua = traduccion.length > 0;
  const parrafos = enQuechua ? traduccion : secciones.map(({ texto }) => texto);

  useEffect(() => {
    const controlador = new AbortController();
    api.salud(controlador.signal).then((salud) => setProveedor(salud.proveedor)).catch(() => {});
    return () => {
      controlador.abort();
      operacion.current?.abort();
    };
  }, []);

  useEffect(() => {
    if (!audio) {
      setAudioUrl("");
      return;
    }
    const url = URL.createObjectURL(audio);
    setAudioUrl(url);
    return () => URL.revokeObjectURL(url);
  }, [audio]);

  useEffect(() => {
    if (audioUrl) void reproductor.current?.play().catch(() => {});
  }, [audioUrl]);

  function reiniciarResultado() {
    setSecciones([]);
    setTraduccion([]);
    setAudio(null);
    setConsentimiento(false);
  }

  async function ejecutar(nombre: Etapa, accion: (controlador: AbortController) => Promise<void>) {
    if (operacion.current) return;
    const controlador = new AbortController();
    operacion.current = controlador;
    setEtapa(nombre);
    setError(null);
    try {
      await accion(controlador);
    } catch (causa) {
      if (!controlador.signal.aborted) {
        setError({
          etapa: causa instanceof ErrorEtapa ? causa.etapa : nombre,
          mensaje: causa instanceof Error ? causa.message : "Algo salió mal. Puedes reintentar.",
        });
      }
    } finally {
      operacion.current = null;
      if (!controlador.signal.aborted) setEtapa(null);
    }
  }

  async function reconocer(nuevo: File, signal: AbortSignal) {
    const tipo = TIPOS[nuevo.name.split(".").pop()?.toLowerCase() ?? ""];
    if (!tipo) throw new Error("Elige un archivo PDF, JPG, PNG, DOCX o TXT.");
    if (nuevo.size === 0) throw new Error("El archivo está vacío.");
    if (nuevo.size > LIMITE_ARCHIVO) throw new Error("El archivo supera el límite de 10 MiB.");
    setArchivo(nuevo);
    setBloques([]);
    setAvisos([]);
    reiniciarResultado();
    const respuesta = await api.extraer(nuevo, tipo, signal);
    if (!respuesta.bloques?.length) throw new Error("No se encontró texto legible.");
    setBloques(respuesta.bloques);
    setAvisos(respuesta.avisos ?? []);
    requestAnimationFrame(() => tituloRevision.current?.focus());
  }

  function seleccionar(nuevo: File | undefined) {
    if (nuevo) void ejecutar("extraer", ({ signal }) => reconocer(nuevo, signal));
  }

  function cargarEjemplo() {
    void ejecutar("extraer", async ({ signal }) => {
      const respuesta = await fetch("/convocatoria-ejemplo.txt", { signal });
      if (!respuesta.ok) throw new Error("No se pudo abrir el documento de ejemplo.");
      const ejemplo = new File([await respuesta.blob()], "convocatoria-ejemplo.txt", { type: "text/plain" });
      await reconocer(ejemplo, signal);
    });
  }

  function soltar(evento: DragEvent<HTMLElement>) {
    evento.preventDefault();
    setArrastrando(false);
    if (operacion.current) return;
    if (evento.dataTransfer.files.length > 1) {
      setError({ etapa: "extraer", mensaje: "Sube un documento a la vez." });
      return;
    }
    seleccionar(evento.dataTransfer.files[0]);
  }

  async function traducirResultado(resultado: Seccion[], signal: AbortSignal) {
    setEtapa("traducir");
    try {
      setTraduccion(await api.traducir(resultado, signal));
      requestAnimationFrame(() => tituloResultado.current?.focus());
    } catch (causa) {
      throw new ErrorEtapa("traducir", causa instanceof Error ? causa.message : "No se pudo traducir la explicación.");
    }
  }

  function generar() {
    if (!consentimiento || !bloques.some(({ texto }) => texto.trim()) || caracteres > LIMITE_TEXTO) return;
    void ejecutar("explicar", async ({ signal }) => {
      const resultado = await api.explicar(bloques, signal);
      setSecciones(resultado);
      setTraduccion([]);
      setAudio(null);
      await traducirResultado(resultado, signal);
    });
  }

  function escuchar() {
    if (audioUrl) {
      void reproductor.current?.play().catch(() => {});
    } else {
      void ejecutar("audio", async ({ signal }) => setAudio(await api.generarAudio(traduccion, signal)));
    }
  }

  return (
    <>
      <header className="barra">
        <div className="contenedor barra-interior">
          <a className="marca" href="./" aria-label="SimiAccess, inicio">
            <span className="marca-icono"><AudioLines size={22} aria-hidden="true" /></span>
            Simi<span>Access</span>
          </a>
          <span className="variante"><Languages size={16} aria-hidden="true" /> Quechua chanka</span>
        </div>
      </header>

      <main className="contenedor">
        <section className="hero" aria-labelledby="titulo-principal">
          <div className="hero-texto">
            <p className="sobrelinea"><span /> DEL ESPAÑOL AL QUECHUA</p>
            <h1 id="titulo-principal">Entiende lo que<br className="corte" /> dice tu <em>documento.</em></h1>
            <p>Sube un documento en español y escucha lo más importante en quechua chanka, la variedad ayacuchana.</p>
          </div>
          <div className="hero-arte" aria-hidden="true">
            <div className="onda">{ONDA.map((altura, indice) => <i key={indice} style={{ height: altura }} />)}</div>
          </div>
        </section>

        <p className="sr-only" role="status">{etapa ? MENSAJES[etapa] : ""}</p>
        <div className="flujo">
          <section className="panel" aria-labelledby="titulo-documento">
            <div className="panel-cabecera">
              <div className="icono-panel"><FileText size={21} aria-hidden="true" /></div>
              <div><h2 id="titulo-documento">Tu documento</h2><p>Selecciona el archivo que quieres entender.</p></div>
            </div>
            <label
              className={`carga ${arrastrando ? "arrastrando" : ""} ${ocupado ? "deshabilitada" : ""}`}
              onDragOver={(evento) => { evento.preventDefault(); if (!ocupado) setArrastrando(true); }}
              onDragLeave={() => setArrastrando(false)}
              onDrop={soltar}
            >
              <input type="file" disabled={ocupado} accept=".pdf,.jpg,.jpeg,.png,.docx,.txt"
                onChange={(evento) => { seleccionar(evento.target.files?.[0]); evento.target.value = ""; }} />
              <span className="carga-icono">{etapa === "extraer" ? <LoaderCircle className="giro" /> : <CloudUpload />}</span>
              <strong>{etapa === "extraer" ? MENSAJES.extraer : "Selecciona un archivo"}</strong>
              <span className="carga-ayuda">o arrástralo hasta aquí</span>
              <span className="formatos">PDF, JPG, PNG, DOCX, TXT · hasta 10 MiB</span>
            </label>
            {archivo && <p className="archivo-actual"><FileText size={16} /> <span>{archivo.name}</span>{bloques.length > 0 && <Check size={16} aria-label="Texto extraído" />}</p>}
            {error?.etapa === "extraer" && <div className="error" role="alert"><CircleAlert size={18} /> <span>{error.mensaje}</span></div>}
            <button disabled={ocupado} className="boton-ejemplo" onClick={cargarEjemplo}>
              <FileText size={16} aria-hidden="true" /> Probar con un documento de ejemplo
            </button>
            <p className="privacidad"><LockKeyhole size={16} aria-hidden="true" /> El archivo se procesa en SimiAccess. El texto solo se envía al proveedor con tu permiso.</p>

            {bloques.length > 0 && (
              <div className="revision">
                <h3 ref={tituloRevision} tabIndex={-1}>Revisa el texto extraído</h3>
                <p>Corrige errores y quita los datos personales antes de continuar.</p>
                {avisos.map((aviso) => <p className="aviso" key={aviso}>{aviso}</p>)}
                {bloques.map((bloque) => (
                  <label className="bloque" key={bloque.id}>
                    <span>{bloque.etiqueta}</span>
                    <textarea
                      rows={Math.min(9, Math.max(3, Math.ceil(bloque.texto.length / 100)))}
                      readOnly={ocupado}
                      value={bloque.texto}
                      onChange={(evento) => {
                        const texto = evento.target.value;
                        setBloques((actuales) => actuales.map((actual) => actual.id === bloque.id ? { ...actual, texto } : actual));
                        reiniciarResultado();
                        setError(null);
                      }}
                    />
                  </label>
                ))}
                <p className={`contador ${caracteres > LIMITE_TEXTO ? "exceso" : ""}`}>{new Intl.NumberFormat("es-PE").format(caracteres)} / 20 000 caracteres</p>
                <label className="consentimiento">
                  <input type="checkbox" checked={consentimiento} disabled={ocupado}
                    onChange={(evento) => setConsentimiento(evento.target.checked)} />
                  <span>Acepto enviar el texto revisado a {proveedor} para generar la explicación.</span>
                </label>
                {error?.etapa === "explicar" && <div className="error" role="alert"><CircleAlert size={18} /> <span>{error.mensaje}</span></div>}
                <button className="boton principal" onClick={generar} disabled={ocupado || !consentimiento || !bloques.some(({ texto }) => texto.trim()) || caracteres > LIMITE_TEXTO}>
                  <Languages size={18} aria-hidden="true" /> {error?.etapa === "explicar" ? "Reintentar explicación" : "Generar explicación"}
                </button>
              </div>
            )}
          </section>

          <section className="panel resultado" aria-labelledby="titulo-resultado" aria-busy={etapa === "traducir" || etapa === "explicar" || etapa === "audio"}>
            <div className="panel-cabecera">
              <div className="icono-panel"><Volume2 size={21} aria-hidden="true" /></div>
              <div>
                <h2 id="titulo-resultado" ref={tituloResultado} tabIndex={-1}>Tu explicación</h2>
                <p>En quechua chanka, en texto y audio.</p>
              </div>
            </div>
            {secciones.length === 0 ? (
              <div className="resultado-vacio">
                <div className="escucha-icono">{etapa === "explicar" ? <LoaderCircle size={29} className="giro" /> : <Headphones size={30} />}</div>
                <strong>{etapa === "explicar" ? MENSAJES.explicar : "Aquí aparecerá tu explicación"}</strong>
                <p>{etapa === "explicar" ? "Estamos revisando el texto que aprobaste." : "Después de revisar el texto, podrás leer y escuchar los puntos principales."}</p>
              </div>
            ) : (
              <div className="explicacion">
                {etapa === "traducir" && <p className="progreso"><LoaderCircle className="giro" size={19} /> {MENSAJES.traducir}</p>}
                {error?.etapa === "traducir" && (
                  <>
                    <div className="error" role="alert"><CircleAlert size={18} /> <span>{error.mensaje}</span></div>
                    <button className="boton secundario" disabled={ocupado} onClick={() => void ejecutar("traducir", ({ signal }) => traducirResultado(secciones, signal))}>
                      <RotateCcw size={17} /> Reintentar traducción
                    </button>
                  </>
                )}
                <div className="lectura" lang={enQuechua ? "quy" : "es"}>
                  {parrafos.map((parrafo, indice) => <p key={indice}>{parrafo}</p>)}
                </div>
                {enQuechua && (
                  <div className="audio">
                    {audioUrl && <audio ref={reproductor} src={audioUrl} controls aria-label="Explicación en quechua chanka" />}
                    {error?.etapa === "audio" && <div className="error" role="alert"><CircleAlert size={18} /> <span>{error.mensaje}</span></div>}
                    {!audioUrl && (
                      <button className="boton principal" disabled={ocupado} onClick={escuchar}>
                        {etapa === "audio" ? <LoaderCircle size={18} className="giro" /> : <Volume2 size={18} aria-hidden="true" />}
                        {etapa === "audio" ? MENSAJES.audio : error?.etapa === "audio" ? "Reintentar audio" : "Escuchar en quechua"}
                      </button>
                    )}
                    {audioUrl && <a className="boton secundario" download="simiaccess-quechua.wav" href={audioUrl}><Download size={18} /> Descargar WAV</a>}
                  </div>
                )}
                <details className="fuentes">
                  <summary>
                    {enQuechua ? "Español y fuentes del documento" : "Fuentes del documento"}
                    <ChevronDown size={15} aria-hidden="true" />
                  </summary>
                  <div className="referencias">
                    {secciones.map(({ texto, fuente }, indice) => (
                      <div key={indice}>
                        {enQuechua && <p>{texto}</p>}
                        <blockquote>
                          {fuente.cita}
                          <cite>{bloques.find(({ id }) => id === fuente.bloque_id)?.etiqueta ?? "Documento"}</cite>
                        </blockquote>
                      </div>
                    ))}
                  </div>
                </details>
                <p className="nota">Explicación automática. Comprueba los datos importantes con el documento original.</p>
              </div>
            )}
          </section>
        </div>
        <footer><span>SimiAccess · SlayHacks 2026</span><span>Quechua ayacuchano (chanka)</span></footer>
      </main>
    </>
  );
}

class ErrorEtapa extends Error {
  constructor(public readonly etapa: Etapa, mensaje: string) {
    super(mensaje);
  }
}

createRoot(document.getElementById("root")!).render(<StrictMode><App /></StrictMode>);
