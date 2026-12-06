import { StrictMode, useEffect, useRef, useState } from "react";
import type { DragEvent } from "react";
import { createRoot } from "react-dom/client";
import {
  AudioLines, Check, CircleAlert, CloudUpload, FileText,
  Headphones, Languages, LoaderCircle, LockKeyhole, Volume2,
} from "lucide-react";
import "@fontsource-variable/dm-sans";
import "@fontsource-variable/fraunces";
import * as api from "./api";
import { ErrorEtapa } from "./api";
import type { Aviso, Bloque, RevisionDocumento, Seccion } from "./api";
import "./styles.css";
import { ResultadoPorSecciones } from "./ResultadoPorSecciones";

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
  explicar: "Preparando la explicación",
  traducir: "Traduciendo",
  audio: "Preparando el audio",
};
const ONDA = [12, 16, 22, 16, 35, 51, 66, 43, 27, 64, 89, 116, 76, 55, 96, 134, 105, 64, 47, 84, 115, 75, 52, 31, 54, 76, 44, 22, 37, 64, 42, 23, 13];
type Etapa = keyof typeof MENSAJES;
type BloqueRevision = Bloque & { quitado?: boolean };

function App() {
  const [archivo, setArchivo] = useState<File | null>(null);
  const [bloques, setBloques] = useState<BloqueRevision[]>([]);
  const [avisos, setAvisos] = useState<string[]>([]);
  const [consentimiento, setConsentimiento] = useState(false);
  const [proveedor, setProveedor] = useState("el proveedor de IA");
  const [secciones, setSecciones] = useState<Seccion[]>([]);
  const [versionResultado, setVersionResultado] = useState(0);
  const [avisosExplicacion, setAvisosExplicacion] = useState<Aviso[][]>([]);
  const [revisionDocumento, setRevisionDocumento] = useState<RevisionDocumento[]>([]);
  const [etapa, setEtapa] = useState<Etapa | null>(null);
  const [mensajeReintento, setMensajeReintento] = useState<string | null>(null);
  const [error, setError] = useState<{ etapa: Etapa; mensaje: string; codigo?: string } | null>(null);
  const [arrastrando, setArrastrando] = useState(false);
  const operacion = useRef<AbortController | null>(null);
  const tituloRevision = useRef<HTMLHeadingElement>(null);
  const tituloResultado = useRef<HTMLHeadingElement>(null);
  const bloquesParaEnviar = bloques.filter(({ quitado, texto }) => !quitado && texto.trim());
  const caracteres = bloquesParaEnviar.reduce((total, bloque) => total + [...bloque.texto.trim()].length, 0);
  const ocupado = etapa !== null;

  useEffect(() => {
    const controlador = new AbortController();
    api.salud(controlador.signal).then((salud) => setProveedor(salud.proveedor)).catch(() => {});
    return () => {
      controlador.abort();
      operacion.current?.abort();
    };
  }, []);

  function reiniciarResultado() {
    setRevisionDocumento([]);
    setAvisosExplicacion([]);
    setSecciones([]);
    setConsentimiento(false);
  }

  function cambiarBloque(id: string, cambios: Partial<Pick<BloqueRevision, "texto" | "quitado">>) {
    setBloques((actuales) => actuales.map((actual) => actual.id === id ? { ...actual, ...cambios } : actual));
    reiniciarResultado();
    setError(null);
  }

  async function ejecutar(nombre: Etapa, accion: (controlador: AbortController) => Promise<void>) {
    if (operacion.current || ocupado) return;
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
          codigo: causa instanceof ErrorEtapa ? causa.codigo : undefined,
        });
      }
    } finally {
      setMensajeReintento(null);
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
    const respuesta = await api.extraer(nuevo, tipo, signal, setMensajeReintento);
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
    if (operacion.current || ocupado) return;
    if (evento.dataTransfer.files.length > 1) {
      setError({ etapa: "extraer", mensaje: "Sube un documento a la vez." });
      return;
    }
    seleccionar(evento.dataTransfer.files[0]);
  }

  function generar() {
    if (!consentimiento || !bloquesParaEnviar.length || caracteres > LIMITE_TEXTO) return;
    void ejecutar("explicar", async ({ signal }) => {
      const resultado = await api.explicar(bloquesParaEnviar, signal, setMensajeReintento);
      setVersionResultado(v => v + 1);
      setSecciones(resultado.secciones);
      setAvisosExplicacion(resultado.avisos);
      setRevisionDocumento(resultado.revision ?? []);
            requestAnimationFrame(() => tituloResultado.current?.focus());
    });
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

        <p className="progreso estado-etapa" role="status" aria-live="polite" aria-atomic="true">
          {mensajeReintento || (etapa ? `${MENSAJES[etapa]}. Puede tardar un poco.` : "")}
        </p>
        {mensajeReintento && <button className="boton secundario" onClick={() => {
          operacion.current?.abort();
          setMensajeReintento(null);
          setEtapa(null);
          if (etapa) setError({ etapa, mensaje: "Se canceló la espera. Puedes reintentar cuando quieras.", codigo: "cancelado" });
        }}>Cancelar espera</button>}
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
                {bloques.map((bloque, indice) => (
                  <div className={`bloque ${bloque.quitado ? "bloque-quitado" : ""}`} key={bloque.id}>
                    <div className="bloque-cabecera">
                      <span id={`etiqueta-${bloque.id}`}>{bloque.etiqueta}</span>
                      <button type="button" className="boton secundario" disabled={ocupado}
                        aria-label={`${bloque.quitado ? "Restaurar" : "Quitar bloque"} ${indice + 1}: ${bloque.etiqueta}`}
                        onClick={() => cambiarBloque(bloque.id, { quitado: !bloque.quitado })}>
                        {bloque.quitado ? "Restaurar" : "Quitar bloque"}
                      </button>
                    </div>
                    {bloque.quitado ? (
                      <p className="bloque-estado">Bloque quitado · No se enviará. Puedes restaurarlo.</p>
                    ) : <textarea
                      aria-labelledby={`etiqueta-${bloque.id}`}
                      rows={Math.min(9, Math.max(3, Math.ceil(bloque.texto.length / 100)))}
                      readOnly={ocupado}
                      value={bloque.texto}
                      onChange={(evento) => cambiarBloque(bloque.id, { texto: evento.target.value })}
                    />}
                  </div>
                ))}
                <p className={`contador ${caracteres > LIMITE_TEXTO ? "exceso" : ""}`}>{new Intl.NumberFormat("es-PE").format(caracteres)} / 20 000 caracteres</p>
                <div className="revision-envio">
                  <p className="envio-contador" role="status">Se enviarán {bloquesParaEnviar.length} de {bloques.length} bloques</p>
                  <label className="consentimiento">
                    <input type="checkbox" checked={consentimiento} disabled={ocupado}
                      onChange={(evento) => setConsentimiento(evento.target.checked)} />
                    <span>Acepto enviar el texto revisado a {proveedor} para generar la explicación.</span>
                  </label>
                </div>
                {!bloquesParaEnviar.length && <p id="sin-bloques" className="aviso">No hay bloques con texto para enviar. Restaura un bloque o escribe texto en uno de los bloques disponibles.</p>}
                {error?.etapa === "explicar" && <div className="error" role="alert"><CircleAlert size={18} /> <span>{error.mensaje}</span></div>}
                <button className="boton principal" onClick={generar}
                  aria-describedby={!bloquesParaEnviar.length ? "sin-bloques" : undefined}
                  disabled={ocupado || !consentimiento || !bloquesParaEnviar.length || caracteres > LIMITE_TEXTO}>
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
              <ResultadoPorSecciones key={versionResultado} secciones={secciones} bloques={bloques}
                avisos={avisosExplicacion} revision={revisionDocumento} onEtapa={setEtapa} />
            )}
          </section>
        </div>
      </main>
        <footer className="contenedor">
          <p>SimiAccess · SlayHacks 2026 · Quechua ayacuchano (chanka)</p>
          <p>SimiAccess es un prototipo: no sustituye a un traductor profesional ni a asesoría especializada.</p>
          <p>El texto revisado se envía a un proveedor externo de IA solo con tu permiso.</p>
          <p>Modelos de Meta: <a href="https://huggingface.co/facebook/nllb-200-distilled-600M">facebook/nllb-200-distilled-600M</a> (traducción)
            {" y "}<a href="https://huggingface.co/facebook/mms-tts-quy/blob/main/README.md">facebook/mms-tts-quy</a> (voz).
            {" Licencia "}<a href="https://creativecommons.org/licenses/by-nc/4.0/">CC BY-NC 4.0</a>.</p>
        </footer>
    </>
  );
}

createRoot(document.getElementById("root")!).render(<StrictMode><App /></StrictMode>);
