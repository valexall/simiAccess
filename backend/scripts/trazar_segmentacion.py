"""Traza local de texto ficticio; no ejecuta modelos ni proveedores.

Uso: py -m backend.scripts.trazar_segmentacion archivo.txt
El contenido se imprime: úsese solo con archivos que se puedan mostrar.
"""
import argparse
import json
from pathlib import Path
import sys

from backend.simiaccess.segmentacion import (
    agrupar_fragmentos, contar_guiones_ocr, dividir_para_voz, fragmentar_citas, reflujo,
    segmentar_parrafos, separar_oraciones, separar_parrafos_seguros, spans_protegidos,
)
from backend.simiaccess.normalizador import normalizar_para_voz


def unidad(texto, limite, clase, **extra):
    return {"texto": texto, "caracteres": len(texto), "limite": limite,
            "estado": "sin_limite" if limite is None else ("excede" if len(texto) > limite else "al_limite" if len(texto) == limite else "dentro"),
            "tipo": clase, **extra}


def trazar(texto):
    original = texto
    texto, cambios = reflujo(texto)
    recompuestas = contar_guiones_ocr(original)
    partes = segmentar_parrafos(texto)
    bloques, agrupados = agrupar_fragmentos(partes)
    salida = {"advertencias": [
        "Las secciones españolas y el quechua real provienen de modelos: no se ejecutan aquí.",
        "N3 y N4 son simulaciones independientes sobre el TXT original; no son salida de Groq ni traducción.",
        "N3 muestra separar_oraciones; la red de seguridad de 512 tokens no se comprueba sin tokenizador.",
        "N4 aplica normalizador de voz a español ficticio solo para caracterizar las reglas; no es quechua producido.",
        "El límite 320 de sección española se diagnostica sobre la entrada simulada, no como sección real.",
    ], "agrupacion_forzada": agrupados,
        "reflujo": {"texto_original": original, "texto": texto, "cambios": cambios,
                    "palabras_recompuestas": recompuestas},
        "spans_protegidos": [{"inicio": i, "fin": f, "texto": texto[i:f]}
                             for i, f in spans_protegidos(texto)], "niveles": {}}
    niveles = salida["niveles"]
    niveles["revision"] = [unidad(b["texto"], None, "bloque", id=b["id"], etiqueta=b["etiqueta"]) for b in bloques]
    niveles["citas"] = [unidad(c.texto, 320, "cita", bloque=b["id"], inicio=c.inicio, fin=c.fin,
                                dividida_por_longitud=c.dividida_por_longitud)
                         for b in bloques for c in fragmentar_citas(b["texto"])]
    niveles["seccion_simulada"] = [unidad(texto.strip(), 320, "entrada_ficticia")]
    niveles["oraciones_nllb_simuladas"] = [unidad(u.texto, None, u.tipo, inicio=u.inicio, fin=u.fin,
        limite_real="512 tokens; no medido") for u in separar_oraciones(texto)]
    voz = normalizar_para_voz(texto)
    niveles["voz_normalizada_simulada"] = [unidad(voz, None, "texto_normalizado")]
    niveles["tts_simulado"] = []
    for p in separar_parrafos_seguros(texto):
        try:
            for fragmento in dividir_para_voz(p.texto, normalizar_para_voz):
                niveles["tts_simulado"].append(unidad(fragmento, 280, "entrada_tts"))
        except ValueError as error:
            niveles["tts_simulado"].append({"tipo": "error", "clase": type(error).__name__, "mensaje": str(error)})
    salida["limites_globales"] = {"bloques": len(bloques), "max_bloques": 10,
        "caracteres_bloques": sum(len(b["texto"]) for b in bloques), "max_caracteres": 20000,
        "max_secciones": 6, "max_caracteres_seccion_quechua": 640}
    return salida


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archivo", type=Path)
    args = parser.parse_args()
    if args.archivo.suffix.lower() != ".txt":
        parser.error("Se requiere un archivo .txt UTF-8")
    texto = args.archivo.read_text(encoding="utf-8-sig")
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(trazar(texto), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
