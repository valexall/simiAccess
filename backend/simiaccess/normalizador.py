"""Normalización de números y siglas para la voz MMS-TTS."""

from datetime import date
import json
import os
import re

UNIDADES = (
    "chusaq",
    "huk",
    "iskay",
    "kimsa",
    "tawa",
    "pichqa",
    "suqta",
    "qanchis",
    "pusaq",
    "isqun",
)

REEMPLAZOS_PREDETERMINADOS = {
    "dnie": "di ini i i",
    "dni": "di ini i",
}

NUMERO = r"(?:[0-9]{1,3}(?:\.[0-9]{3})+(?:,[0-9]+)?|[0-9]{1,3}(?:,[0-9]{3})+\.[0-9]+|[0-9]+(?:[.,][0-9]+)?)"
PATRON_VOZ = re.compile(
    rf"(?<!\w)(?:"
    rf"(?P<fecha>[0-9]{{4}}(?P<iso>[-/])[0-9]{{1,2}}(?P=iso)[0-9]{{1,2}}"
    rf"|[0-9]{{1,2}}(?P<peru>[-/])[0-9]{{1,2}}(?P=peru)[0-9]{{4}})"
    rf"|(?P<hora>(?:[01]?[0-9]|2[0-3]):[0-5][0-9])"
    rf"|(?P<moneda>S/\.?|PEN\b)\s*(?P<monto>[−-]?{NUMERO})"
    rf"|(?P<codigo>[0-9]+(?:-[0-9]+)+)(?![-.,][0-9])"
    rf"|(?P<numero>[−-]?{NUMERO})(?P<porcentaje>\s*%)?"
    rf")(?!\w)",
    re.IGNORECASE,
)


class NormalizadorNoConfigurado(RuntimeError):
    """La configuración de normalización no es válida."""


def _unidad_con_yuq(unidad):
    sufijo = "niyuq" if unidad.endswith(("k", "y")) else "yuq"
    return f"{unidad}{sufijo}"


def _numero_a_palabras(numero):
    if len(numero) > 1 and numero.startswith("0"):
        return " ".join(UNIDADES[int(digito)] for digito in numero)
    if len(numero) >= 7:
        return " ".join(UNIDADES[int(digito)] for digito in numero)

    valor = int(numero)
    if valor < 10:
        return UNIDADES[valor]
    if valor < 20:
        return "chunka" if valor == 10 else f"chunka {_unidad_con_yuq(UNIDADES[valor % 10])}"
    if valor < 100:
        decenas, unidades = divmod(valor, 10)
        texto = f"{UNIDADES[decenas]} chunka"
        return texto if not unidades else f"{texto} {_unidad_con_yuq(UNIDADES[unidades])}"
    if valor < 1000:
        centenas, resto = divmod(valor, 100)
        texto = "pachak" if centenas == 1 else f"{UNIDADES[centenas]} pachak"
        return texto if not resto else f"{texto} {_numero_a_palabras(str(resto))}"
    if valor < 1_000_000:
        millares, resto = divmod(valor, 1000)
        texto = "waranqa" if millares == 1 else f"{_numero_a_palabras(str(millares))} waranqa"
        return texto if not resto else f"{texto} {_numero_a_palabras(str(resto))}"
    return " ".join(UNIDADES[int(digito)] for digito in numero)


def _reemplazos():
    reemplazos = dict(REEMPLAZOS_PREDETERMINADOS)
    configuracion = os.environ.get("SIMIACCESS_TTS_REPLACEMENTS", "")
    if not configuracion:
        return reemplazos
    try:
        personalizados = json.loads(configuracion)
    except json.JSONDecodeError as error:
        raise NormalizadorNoConfigurado(
            "SIMIACCESS_TTS_REPLACEMENTS debe ser un objeto JSON."
        ) from error
    if not isinstance(personalizados, dict) or any(
        not isinstance(clave, str)
        or not clave.strip()
        or not isinstance(valor, str)
        or not valor.strip()
        for clave, valor in personalizados.items()
    ):
        raise NormalizadorNoConfigurado(
            "Cada regla de SIMIACCESS_TTS_REPLACEMENTS debe tener texto de entrada y salida."
        )
    reemplazos.update({clave.strip().casefold(): valor.strip() for clave, valor in personalizados.items()})
    return reemplazos


def _digitos(numero):
    return " ".join(UNIDADES[int(digito)] for digito in numero)


def _cantidad(valor):
    signo = "menos " if valor.startswith(("-", "−")) else ""
    valor = valor.lstrip("-−")
    if "." in valor and "," in valor:
        decimal = "." if valor.rfind(".") > valor.rfind(",") else ","
        entero, fraccion = valor.rsplit(decimal, 1)
        return f"{signo}{_numero_a_palabras(entero.replace('.', '').replace(',', ''))} coma {_digitos(fraccion)}"
    if re.fullmatch(r"[0-9]{1,3}(?:\.[0-9]{3})+", valor):
        return signo + _numero_a_palabras(valor.replace(".", ""))
    partes = re.split(r"[.,]", valor)
    if len(partes) == 2:
        return f"{signo}{_numero_a_palabras(partes[0])} coma {_digitos(partes[1])}"
    return signo + _numero_a_palabras(valor)


def _fecha(texto, iso):
    campos = re.split(r"[-/]", texto)
    anio, mes, dia = campos if iso else campos[::-1]
    try:
        fecha = date(int(anio), int(mes), int(dia))
    except ValueError:
        return ", ".join(_numero_a_palabras(campo) for campo in campos)
    return (
        f"{_numero_a_palabras(str(fecha.day))} punchaw, "
        f"{_numero_a_palabras(str(fecha.month))} killa, "
        f"{_numero_a_palabras(str(fecha.year))} wata"
    )


def normalizar_para_voz(texto):
    reemplazos = _reemplazos()
    for termino in sorted(reemplazos, key=len, reverse=True):
        patron = re.compile(rf"(?<!\w){re.escape(termino)}(?!\w)", re.IGNORECASE)
        texto = patron.sub(lambda _: reemplazos[termino], texto)

    def normalizar_numero(coincidencia):
        if fecha := coincidencia.group("fecha"):
            return _fecha(fecha, coincidencia.group("iso"))
        if hora := coincidencia.group("hora"):
            horas, minutos = (int(valor) for valor in hora.split(":"))
            palabras = f"{_numero_a_palabras(str(horas))} ura"
            if minutos:
                palabras += f" {_numero_a_palabras(str(minutos))} minutu"
            return palabras
        if monto := coincidencia.group("monto"):
            return f"{_cantidad(monto)} sulis"
        if codigo := coincidencia.group("codigo"):
            return ", ".join(_digitos(grupo) for grupo in codigo.split("-"))
        palabras = _cantidad(coincidencia.group("numero"))
        return f"{palabras} por ciento" if coincidencia.group("porcentaje") else palabras

    return PATRON_VOZ.sub(normalizar_numero, texto).lower()
