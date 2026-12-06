import { useEffect, useRef, useState } from "react";
import { ChevronDown, ChevronLeft, ChevronRight, CircleAlert, Download, LoaderCircle, Volume2 } from "lucide-react";
import type { Aviso, Bloque, Etapa, RevisionDocumento, Seccion } from "./api";
import { AvisosSeccion } from "./AvisosSeccion";
import { usePreparacionSecciones } from "./usePreparacionSecciones";
export function ResultadoPorSecciones({ secciones, bloques, avisos, revision = [], onEtapa }: {
  secciones: Seccion[]; bloques: Bloque[]; avisos: Aviso[][]; revision?: RevisionDocumento[];
  onEtapa: (etapa: Etapa | null) => void;
}) {
  const { partes, solicitud, trabajo, espera, preparar, precargar, cancelar, falloAudio } = usePreparacionSecciones(secciones);
  const [indice, setIndice] = useState(0);
  const [enlace, setEnlace] = useState<{ audio: Blob; url: string } | null>(null);
  const [bloqueado, setBloqueado] = useState(false);
  const [velocidad, setVelocidad] = useState("1.0");

  const [reproduciendo, setReproduciendo] = useState(false);
  const continuar = useRef(false);
  const reproductor = useRef<HTMLAudioElement>(null);
  const actual = partes[indice];
  const seccion = secciones[indice];
  const url = enlace?.audio === actual.audio ? enlace?.url : undefined;
  const ocupado = solicitud?.indice === indice || trabajo?.indice === indice;
  const etapaActual = ocupado ? (actual.texto ? "audio" : "traducir") : null;
  const siguiente = partes[indice + 1];
  const avisosActuales = [...(avisos[indice] ?? []), ...(actual.avisos ?? [])]
    .filter((aviso, i, todos) => todos.findIndex(a => a.tipo === aviso.tipo && a.nivel === aviso.nivel && a.detalle === aviso.detalle) === i);

  useEffect(() => { onEtapa(etapaActual); }, [etapaActual, onEtapa]);

  useEffect(() => {
    preparar(0, false);
    // La explicación se remonta al cambiar de documento o regenerarla.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!actual.audio) { setEnlace(null); return; }
    const nueva = URL.createObjectURL(actual.audio);
    setEnlace({ audio: actual.audio, url: nueva });
    return () => URL.revokeObjectURL(nueva);
  }, [actual.audio]);

  useEffect(() => {
    let vigente = true;
    setBloqueado(false);
    if (url && continuar.current && reproductor.current) {
      reproductor.current.playbackRate = Number(velocidad);
      void reproductor.current.play().catch(() => { if (vigente) setBloqueado(true); });
    }
    return () => { vigente = false; };
    // Cambiar la velocidad no reanuda el audio pausado.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [url]);

  useEffect(() => {
    precargar(reproduciendo && siguiente ? indice + 1 : null);
    // Solo la reproducción real autoriza anticipar una sección, nunca una cadena completa.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [reproduciendo, indice]);

  function ir(nuevo: number, seguir = reproduciendo) {
    if (nuevo < 0 || nuevo >= partes.length || nuevo === indice) return;
    reproductor.current?.pause();
    continuar.current = seguir;
    setReproduciendo(false);
    setIndice(nuevo);
    preparar(nuevo, seguir);
  }

  function escuchar() {
    continuar.current = true;
    if (url) void reproductor.current?.play().catch(() => setBloqueado(true));
    else preparar(indice, true);
  }

  const etiqueta = (id: string) => bloques.find(b => b.id === id)?.etiqueta ?? "Documento";

  return <div className="explicacion por-secciones">
    {partes.length > 1 && <p className="avance-lectura">Parte {indice + 1} de {partes.length}</p>}
    <div className="lectura" lang={actual.texto ? "quy" : "es"}>
      <p>{actual.texto ?? seccion.texto}</p>
      <AvisosSeccion avisos={(actual.texto ? avisosActuales : avisos[indice] ?? []).filter(a => a.nivel === "warning")} />
    </div>
    {(espera?.indice === indice || (ocupado && !actual.texto)) && <p className="progreso" role="status" aria-live="polite">
      <LoaderCircle className="giro" size={18} aria-hidden="true" />
      {espera?.indice === indice ? espera.mensaje : "Preparando esta parte…"}
    </p>}
    {espera?.indice === indice && <button className="boton secundario" onClick={cancelar}>Cancelar espera</button>}
    {actual.error && <>
      <div className="error" role="alert"><CircleAlert size={18} aria-hidden="true" /><span>{actual.error.mensaje}</span></div>
      <button className="boton secundario" disabled={ocupado} onClick={() => preparar(indice, actual.error?.etapa === "audio" || continuar.current, true)}>
        {actual.error.etapa === "audio" ? "Reintentar audio" : "Reintentar traducción"}
      </button>
    </>}
    {actual.texto && !actual.error && <div className="audio">
      {url ? <audio key={indice} ref={reproductor} src={url} controls aria-label="Explicación en quechua chanka"
        onLoadedMetadata={() => { if (reproductor.current) reproductor.current.playbackRate = Number(velocidad); }}
        onPlaying={() => { continuar.current = true; setBloqueado(false); setReproduciendo(true); }}
        onPause={e => {
          if (e.currentTarget !== reproductor.current) return;
          continuar.current = false; setReproduciendo(false);
        }}
        onEnded={() => { continuar.current = false; setReproduciendo(false); ir(indice + 1, true); }}
        onError={() => { setReproduciendo(false); falloAudio(indice); }} />
        : <button className="boton principal" disabled={ocupado} onClick={escuchar}>
          {ocupado ? <LoaderCircle size={18} className="giro" aria-hidden="true" /> : <Volume2 size={18} aria-hidden="true" />}
          {ocupado ? "Preparando el audio…" : "Escuchar en quechua"}
        </button>}
      {bloqueado && <p className="nota" role="status">Toca ▶ para escuchar</p>}
    </div>}
    <details className="fuentes" key={indice}>
      <summary>Ver español y original<ChevronDown size={15} aria-hidden="true" /></summary>
      <div className="referencias" lang="es">
        <p>{seccion.texto}</p><AvisosSeccion avisos={avisosActuales} />
        <blockquote>{seccion.fuente.cita}<cite>{etiqueta(seccion.fuente.bloque_id)}</cite></blockquote>
        <p className="nota">Los avisos ayudan a revisar. Que no haya avisos no garantiza que todo esté bien.</p>
      </div>
    </details>
    <details className="opciones-audio">
      <summary>Opciones de audio<ChevronDown size={15} aria-hidden="true" /></summary>
      <div className="opciones-contenido">
        {partes.length > 1 && <div className="control-parte">
          <label htmlFor="parte-audio">Ir a una parte</label>
          <nav className="navegacion-secciones" aria-label="Partes de la explicación">
            <button className="boton secundario" title="Parte anterior" aria-label="Anterior"
              disabled={indice === 0} onClick={() => ir(indice - 1)}><ChevronLeft size={20} aria-hidden="true" /></button>
            <select id="parte-audio" value={indice} onChange={e => ir(Number(e.target.value))}>
              {secciones.map((s, i) => <option key={i} value={i}>
                Parte {i + 1} de {partes.length} · {s.texto.length > 65 ? s.texto.slice(0, 65).replace(/\s+\S*$/, "") + "…" : s.texto}
              </option>)}
            </select>
            <button className="boton secundario" title="Parte siguiente" aria-label="Siguiente"
              disabled={indice === partes.length - 1} onClick={() => ir(indice + 1)}><ChevronRight size={20} aria-hidden="true" /></button>
          </nav>
        </div>}
        <fieldset className="control-velocidad">
          <legend>Velocidad de lectura</legend>
          <div className="ritmos-audio">
            {[{ valor: "1.0", etiqueta: "Normal" }, { valor: "0.85", etiqueta: "Más despacio" }].map(({ valor, etiqueta }) =>
              <label key={valor}>
                <input className="sr-only" type="radio" name="velocidad-audio" value={valor} checked={velocidad === valor}
                  onChange={() => {
                    setVelocidad(valor);
                    if (reproductor.current) reproductor.current.playbackRate = Number(valor);
                  }} />
                <span>{etiqueta}</span>
              </label>)}
          </div>
        </fieldset>
        <div className="descarga-parte">
          <p id="detalle-descarga">{url ? `Solo la parte ${indice + 1} · Formato WAV` : "Escucha esta parte para preparar la descarga."}</p>
          {url ? <a className="boton secundario" download={`simiaccess-seccion-${indice + 1}.wav`} href={url}
            aria-describedby="detalle-descarga"><Download size={18} aria-hidden="true" />Descargar audio</a>
            : <button className="boton secundario" disabled aria-describedby="detalle-descarga">
              <Download size={18} aria-hidden="true" />Descargar audio
            </button>}
        </div>
      </div>
    </details>
    {revision.length > 0 && <details className="revision-datos">
      <summary><CircleAlert size={18} aria-hidden="true" />Hay datos por comprobar</summary>
      <p>Estos fragmentos podrían contener datos o condiciones que faltan en la explicación. Compáralos con el original.</p>
      <div className="referencias" lang="es">{revision.map(({ fuente, motivos }, i) => <div key={i}>
        <p>{motivos.join(" ")}</p>
        <blockquote>{fuente.cita}<cite>{etiqueta(fuente.bloque_id)}</cite></blockquote>
      </div>)}</div>
    </details>}
  </div>;
}
