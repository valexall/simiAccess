"""Avisos heurísticos de datos críticos, sin servicios, modelos, logs ni estado.

Las funciones devuelven diccionarios JSON con nivel, tipo y detalle. Una lista
vacía no certifica fidelidad. Reconocen formatos explícitos de fechas y horas;
no comprenden el quechua, cantidades en palabras, negaciones ni el sentido del texto.
La cita de una explicación puede tener menos contexto que el documento entero.
"""

import re
import unicodedata
from datetime import date
from typing import Literal, TypedDict

from .segmentacion import fragmentar_citas, separar_oraciones


class Aviso(TypedDict):
    nivel: Literal["info", "warning"]
    tipo: str
    detalle: str


# Las cifras generales conservan su forma escrita. Fechas y horas con formato
# explícito se comparan por valor para admitir las formas legibles del prompt.
_CIFRA = re.compile(r"(?<!\w)\d+(?:[.,:/-]\d+)*(?:\s*%)?(?!\w)")
_MESES = {nombre: i for i, nombre in enumerate(("enero", "febrero", "marzo", "abril", "mayo", "junio",
          "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"), 1)}
_MESES["setiembre"] = 9
_FECHA_NUMERICA = re.compile(r"(?<![\w/.-])(\d{1,2})([/.-])(\d{1,2})\2(\d{4})(?![\w/-]|\.\d)")
_FECHA_LEGIBLE = re.compile(
    r"\b(\d{1,2})\s+de\s+(" + "|".join(_MESES) + r")\s+(?:de[l]?\s+)?(\d{4})(?!\w)", re.I)
_HORA = re.compile(
    r"(?<![\w/:])(?P<hora>\d{1,2})(?::(?P<minutos>\d{2}))?"
    r"(?:\s*(?P<periodo>a\.?\s*m\.?|p\.?\s*m\.?|de la ma[ñn]ana|de la tarde|de la noche|del mediod[ií]a))?"
    r"(?![\w/:])", re.I)
# El patrón acepta DNIykita como conservación literal de DNI, sin vocabulario
# quechua. No acepta ADNIs como DNI ni siglas escritas con puntos (D.N.I.).
_SIGLA = re.compile(r"(?<!\w)[A-ZÁÉÍÓÚÜÑ]{2,}(?![A-ZÁÉÍÓÚÜÑ])")
_RESTRICCIONES = (
    ("exclusividad", re.compile(r"\b(?:solo|solamente|unicamente|exclusivamente)\b")),
    ("obligacion", re.compile(r"\b(?:obligatori[oa]s?|es requisito|son requisitos)\b")),
)


def _normalizar(texto: str) -> str:
    return unicodedata.normalize("NFC", texto)


def _sin_acentos(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texto.casefold())
                   if not unicodedata.combining(c))


def _cifras(texto: str) -> set[str]:
    return {re.sub(r"\s+", "", m.group()) for m in _CIFRA.finditer(texto)}


def _valor_hora(coincidencia):
    hora = int(coincidencia["hora"])
    minutos = int(coincidencia["minutos"] or 0)
    periodo = _sin_acentos(coincidencia["periodo"] or "").replace(".", "").replace(" ", "")
    if minutos > 59 or hora > 23:
        return None
    if periodo:
        if not 1 <= hora <= 12:
            return None
        if periodo == "am":
            hora %= 12
        elif periodo == "pm" or periodo == "delatarde":
            hora = hora % 12 + 12
        elif periodo == "delamanana":
            if hora == 12:  # «12 de la mañana» puede referirse al mediodía.
                return None
        elif periodo == "delanoche":
            if hora == 12:
                hora = 0
            elif hora >= 6:
                hora += 12
            else:
                return None
        elif periodo == "delmediodia":
            if hora != 12:
                return None
    elif coincidencia["minutos"] is None:
        return None  # Un número aislado no se interpreta como una hora.
    return ("hora", hora, minutos)


def _valores_cifras(texto):
    valores = {}
    spans = []

    def registrar(coincidencia, clave):
        if clave is None or any(inicio < coincidencia.end() and fin > coincidencia.start() for inicio, fin in spans):
            return
        spans.append(coincidencia.span())
        valores.setdefault(clave, set()).add(coincidencia[0])

    for coincidencia in _FECHA_NUMERICA.finditer(texto):
        dia, _, mes, ano = coincidencia.groups()
        # Sin metadatos de formato, 04/05 puede ser día/mes o mes/día.
        if int(dia) <= 12 and int(dia) != int(mes):
            continue
        try:
            registrar(coincidencia, ("fecha", date(int(ano), int(mes), int(dia))))
        except ValueError:
            pass
    for coincidencia in _FECHA_LEGIBLE.finditer(texto):
        dia, mes, ano = coincidencia.groups()
        try:
            registrar(coincidencia, ("fecha", date(int(ano), _MESES[mes.casefold()], int(dia))))
        except ValueError:
            pass
    for coincidencia in _HORA.finditer(texto):
        registrar(coincidencia, _valor_hora(coincidencia))
    resto = list(texto)
    for inicio, fin in spans:
        resto[inicio:fin] = " " * (fin - inicio)
    for cifra in _cifras("".join(resto)):
        valores[("cifra", cifra)] = {cifra}
    return valores


def _diferencias_cifras(origen, resultado):
    originales, finales = _valores_cifras(origen), _valores_cifras(resultado)
    perdidas = {valor for clave in originales.keys() - finales.keys() for valor in originales[clave]}
    nuevas = {valor for clave in finales.keys() - originales.keys() for valor in finales[clave]}
    return perdidas, nuevas


def _siglas_perdidas(origen: str, resultado: str) -> list[str]:
    # Todo un título en mayúsculas no se trata como una lista de siglas. Esta
    # precaución también deja fuera documentos íntegramente en mayúsculas.
    if not any(c.islower() for c in origen):
        return []
    siglas = {m.group() for m in _SIGLA.finditer(origen)}
    return [sigla for sigla in sorted(siglas) if not re.search(
        rf"(?<!\w){re.escape(sigla.casefold())}(?!\w)", resultado.casefold()
    ) and not re.search(
        rf"(?<!\w){re.escape(sigla)}(?=[a-záéíóúüñ]|\b)", resultado
    )]


def _datos(origen: str, resultado: str, *, traduccion: bool) -> list[Aviso]:
    avisos: list[Aviso] = []
    if traduccion:
        # No interpretar meses ni referencias horarias en quechua. Comparar
        # sus cifras como antes, sin exigirle las formas gramaticales españolas.
        originales, finales = _cifras(origen), _cifras(resultado)
        perdidas, nuevas = originales - finales, finales - originales
    else:
        perdidas, nuevas = _diferencias_cifras(origen, resultado)
    if perdidas:
        avisos.append({
            "nivel": "warning" if traduccion else "info",
            "tipo": "cifra_perdida",
            "detalle": "Hay cifras del original que no aparecen igual en este texto: "
                       + ", ".join(sorted(perdidas)) + ". Confirma su significado en el documento.",
        })
    if nuevas:
        avisos.append({
            "nivel": "warning", "tipo": "cifra_nueva",
            "detalle": "Hay cifras que no aparecen igual en la fuente: "
                       + ", ".join(sorted(nuevas)) + ". Revisa si corresponden al documento.",
        })
    if perdidas := _siglas_perdidas(origen, resultado):
        avisos.append({
            "nivel": "warning" if traduccion else "info", "tipo": "sigla_perdida",
            "detalle": "No se encontraron estas siglas de la fuente: "
                       + ", ".join(perdidas) + ". Revisa si se conserva la información.",
        })
    return avisos


def verificar_explicacion(cita: str, texto: str, *, contexto: str | None = None) -> list[Aviso]:
    """Comprueba datos nuevos en la sección y omisiones en la explicación completa.

    Una omisión en un resumen es informativa. Una restricción o cifra nueva
    requiere revisión. La coincidencia léxica no entiende negaciones ni a qué
    sujeto se aplica una restricción (puede producir falsos avisos u omisiones).
    """
    cita, texto = _normalizar(cita), _normalizar(texto)
    avisos = _datos(cita, texto, traduccion=False)
    if contexto is not None:
        avisos = [aviso for aviso in avisos if aviso["nivel"] != "info"]
        avisos.extend(aviso for aviso in _datos(cita, _normalizar(contexto), traduccion=False)
                      if aviso["nivel"] == "info")
    fuente, explicacion = _sin_acentos(cita), _sin_acentos(texto)
    if any(patron.search(explicacion) and not patron.search(fuente)
           for _nombre, patron in _RESTRICCIONES):
        avisos.append({
            "nivel": "warning", "tipo": "restriccion_nueva",
            "detalle": "La explicación podría añadir una condición de exclusividad u obligación. "
                       "Comprueba quién puede participar y qué se exige en el documento original.",
        })
    return avisos


def verificar_traduccion(es: str, quy: str) -> list[Aviso]:
    """Compara cifras y siglas escritas; no valida idioma, sentido ni calidad.

    Cambios de formato y cantidades expresadas con palabras pueden generar
    avisos aunque el significado se conserve. No interpreta fechas u horas en
    quechua. Los sufijos en minúsculas tras
    una sigla se aceptan como conservación literal, sin análisis lingüístico.
    """
    return _datos(_normalizar(es), _normalizar(quy), traduccion=True)


# Señales de revisión en español; no son una comprobación de equivalencia.
_REQUISITO = re.compile(
    r"\b(?:requisitos?|debe\w*|obligatori\w*|lleva\w*|presenta\w*|adjunta\w*|"
    r"entrega\w*|exig\w*|acredita\w*|copias?|fotocopias?|documentos?|dni)\b"
)
_CONDICIONES = (
    ("negación", re.compile(r"\b(?:no|nunca|jamas|ningun[oa]?s?|tampoco|ni|prohibid\w*)\b")),
    ("excepción o exclusividad", re.compile(r"\b(?:solo|solamente|unicamente|exclusivamente|excepto|salvo)\b")),
    ("copia", re.compile(r"\b(?:copias?|fotocopias?)\b")),
    ("tipo de copia", re.compile(r"\b(?:simples?|legalizad[oa]s?|certificad[oa]s?)\b")),
    ("vigencia", re.compile(r"\b(?:vigentes?|actualizad[oa]s?)\b")),
    ("plazo sin ampliación", re.compile(r"\b(?:sin prorroga|improrrogable|sin ampliacion)\b")),
    ("condición", re.compile(r"\b(?:siempre que|a condicion de|solo si|siempre y cuando|en caso de)\b")),
    ("fin del plazo", re.compile(r"\b(?:antes de|a mas tardar|hasta)\b")),
    ("inicio del plazo", re.compile(r"\b(?:a partir de|desde)\b")),
    ("periodicidad", re.compile(r"\b(?:mensual\w*|anual\w*|semanal\w*|por mes|por ano|pago unico|subsidio unico)\b")),
)


def revisar_cobertura(bloques, secciones):
    """Busca posibles omisiones también en unidades sin cita seleccionada.

    Compara formas escritas con las secciones cuyas citas se solapan con la
    unidad original. Una paráfrasis válida puede generar un aviso. No detecta
    todas las omisiones ni certifica que una condición mantenga su significado.
    Cada hallazgo conserva una cita literal del texto revisado.
    """
    pendientes = []
    for bloque in bloques:
        referencias = []
        for seccion in secciones:
            if seccion.fuente.bloque_id != bloque.id:
                continue
            cita = seccion.fuente.cita
            inicio = bloque.texto.find(cita)
            while inicio >= 0:
                referencias.append((inicio, inicio + len(cita), seccion.texto))
                inicio = bloque.texto.find(cita, inicio + len(cita))
        requisitos = False
        for unidad in separar_oraciones(bloque.texto):
            original = _sin_acentos(unidad.texto)
            if unidad.tipo in {"titulo", "encabezado"}:
                requisitos = bool(_REQUISITO.search(original))
                if re.fullmatch(r"(?:requisitos?|documentos?)(?:\s+(?:de|para)\s+[^:]+)?\s*:?", original):
                    continue
            relacionadas = " ".join(texto for inicio, fin, texto in referencias
                                    if inicio < unidad.fin and fin > unidad.inicio)
            resultado = _sin_acentos(relacionadas)
            motivos = []
            cifras, _ = _diferencias_cifras(unidad.texto, relacionadas)
            if cifras:
                motivos.append("Hay cifras que no aparecen igual en la explicación asociada: "
                               + ", ".join(sorted(cifras)) + ".")
            if siglas := _siglas_perdidas(unidad.texto, relacionadas):
                motivos.append("Comprueba estos documentos o siglas: " + ", ".join(siglas) + ".")
            senales = [nombre for nombre, patron in _CONDICIONES
                       if patron.search(original) and not patron.search(resultado)]
            if senales:
                motivos.append("Revisa si se conserva: " + ", ".join(senales) + ".")
            if not relacionadas and (_REQUISITO.search(original) or (requisitos and unidad.tipo == "item")):
                motivos.append("Este posible requisito no tiene una sección con una fuente asociada.")
            if motivos:
                for cita in fragmentar_citas(unidad.texto):
                    pendientes.append({"fuente": {"bloque_id": bloque.id, "cita": cita.texto},
                                       "motivos": motivos.copy()})
    return pendientes
