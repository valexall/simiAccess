import { CircleAlert } from "lucide-react";
import type { Aviso } from "./api";

export function AvisosSeccion({ avisos = [] }: { avisos?: Aviso[] }) {
  const informativos = avisos.filter(({ nivel }) => nivel === "info");
  return <div className="avisos-seccion" lang="es">
    {avisos.filter(({ nivel }) => nivel === "warning").map(({ tipo, detalle }, i) => (
      <div className="dato-warning" key={`${tipo}-${i}`}>
        <CircleAlert size={18} aria-hidden="true" />
        <div><strong>Revisa este dato</strong><span>{detalle}</span></div>
      </div>
    ))}
    {informativos.length > 0 && <p className="dato-info">Confirma en el documento: {informativos.map(({ detalle }) => detalle).join(" ")}</p>}
  </div>;
}
