"""Genera traducciones y latencias para revisar los dos motores fuera de la API."""

import argparse
import json
import os
from pathlib import Path
from time import perf_counter

from backend.simiaccess.motor import BASE_TRADUCCION, EntradaNoProcesable, InferenciaIncompleta, Motor, TiempoInferenciaAgotado

FRASES = (
    "Inscríbete antes del 12/12/2026.",
    "La reunión es el 15/12/2026 a las 9 de la mañana.",
    "No se cobra por participar.",
    "Hay 25 cupos en total.",
    "El costo total es S/ 1.250,50.",
    "Entrega el formulario y una copia de tu DNI.",
    "No entregues el documento original.",
    "El taller se realizará en la biblioteca comunitaria de Quinua.",
    "María Quispe recibirá las solicitudes.",
    "Las personas inscritas recibirán semillas.",
    "Trae una botella de agua y un recipiente reutilizable.",
    "El registro abre de lunes a viernes.",
    "Llama al 315-2700 si necesitas información.",
    "La segunda cuota vence el 20 de enero.",
    "Guarda tu constancia con el código 00458912.",
    "El descuento es del 50 %.",
    "La persona solicitante debe firmar en la página 3.",
    "Solo pueden participar personas mayores de 18 años.",
    "Revisa el aviso en la recepción antes de salir.",
    "Si llueve, la actividad se traslada al salón comunal.",
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--modelo", default=BASE_TRADUCCION)
    parser.add_argument("--beams", type=int, choices=range(1, 6), default=4)
    parser.add_argument("--ct2", help="Directorio del modelo convertido a CTranslate2 INT8.")
    parser.add_argument("--salida", type=Path)
    opciones = parser.parse_args()
    os.environ["SIMIACCESS_TRANSLATION_MODEL"] = opciones.modelo
    os.environ["SIMIACCESS_TRANSLATION_BEAMS"] = str(opciones.beams)
    os.environ["SIMIACCESS_TRANSLATION_BACKEND"] = "ct2" if opciones.ct2 else "torch"
    if opciones.ct2:
        os.environ["SIMIACCESS_CT2_MODEL_DIR"] = opciones.ct2
    motor = Motor()
    motor.traducir("Buenos días.")
    resultados = []
    for frase in FRASES:
        inicio = perf_counter()
        resultado = {"es": frase}
        try:
            resultado["quy"] = motor.traducir(frase)
        except (EntradaNoProcesable, InferenciaIncompleta, TiempoInferenciaAgotado) as error:
            resultado["error"] = str(error)
        resultado["segundos"] = round(perf_counter() - inicio, 3)
        resultados.append(resultado)
    salida = json.dumps(resultados, ensure_ascii=False, indent=2)
    if opciones.salida:
        opciones.salida.parent.mkdir(parents=True, exist_ok=True)
        opciones.salida.write_text(salida + "\n", encoding="utf-8")
    else:
        print(salida)


if __name__ == "__main__":
    main()
