"""Segmentación pura para revisión, citas, traducción y voz, sin modelos.

Las unidades de oración/cita conservan offsets del texto recibido. El reflujo
se aplica por separado durante la extracción. El agrupamiento de revisión
conserva sus reglas previas: títulos de hasta 80 caracteres unidos al párrafo
siguiente, fragmentos menores de 40 unidos al vecino y máximo de diez bloques.
"""

from dataclasses import dataclass
import re
from typing import TypedDict

from .normalizador import PATRON_VOZ

MAX_TITULO = 80
MAX_ETIQUETA = 60
MIN_PARRAFO = 40
MAX_BLOQUES_REVISION = 10
LONGITUD_ORIENTATIVA_BLOQUE = 480
SEPARADOR = re.compile(r"\n[ \t]*\n(?:[ \t]*\n)*")
LINEA_EN_BLANCO = re.compile(r"(?:\r?\n|\r(?!\n))[ \t]*(?:\r?\n|\r(?!\n))")

MARCADOR = re.compile(r"^(?:[•–*·-]|\d+[.)]|[a-zA-Z]\))\s+")
GUION_OCR = re.compile(r"(?<=[^\W\d_])-\n(?=[^\W\d_])")
AM_PM = re.compile(r"\b[ap]\.\s*m\.", re.I)
DATOS = re.compile(
    r"\bdel\s+\d{1,2}\s+al\s+\d{1,2}\s+de\s+[a-záéíóúüñ]+"
    r"|\bN\.[°º]\s*\d+"
    r"|(?<!\w)(?:\+\d{1,3}[ \t]*)?\(\d{1,4}\)[ \t]*\d{2,4}(?:[ \t-]\d{2,4}){1,3}(?!\w)"
    r"|(?<!\w)\+?\d{1,3}(?:[ \t-]\d{2,4}){2,4}(?!\w)", re.I,
)
SIGLA_CODIGO = re.compile(
    r"\b[A-ZÁÉÍÓÚÜÑ]{1,3}\.(?:[ \t]*[A-ZÁÉÍÓÚÜÑ]{1,3}\.)+"
    r"|\b(?=\w*\d)(?=\w*[A-Za-z])[A-Za-z0-9]+(?:[-/][A-Za-z0-9]+)*\b"
    r"|\b[A-Za-z]+(?:[-/][A-Za-z0-9]+)+\b"
    r"|\b[A-ZÁÉÍÓÚÜÑ]{2,}\b"
)
ABREVIATURA = re.compile(r"\b(?:Sr|Sra|Dr|Dra|Av|Jr|Uds?|núm|pág|[A-Z])\.$", re.I)
FIN_ORACION = re.compile(r'[.!?…]+[»"”)\]]*(?=\s+[¿¡«(“\["A-ZÁÉÍÓÚÜÑ])')
CIERRES = '»"”)]'


class EntradaNoProcesable(ValueError):
    """Un dato o una palabra indivisible supera el límite permitido."""


@dataclass(frozen=True)
class Unidad:
    texto: str
    inicio: int
    fin: int
    tipo: str = "oracion"
    dividida_por_longitud: bool = False


def _fusionar(spans):
    unidos = []
    for inicio, fin in sorted(spans):
        if unidos and inicio < unidos[-1][1]:
            unidos[-1] = (unidos[-1][0], max(fin, unidos[-1][1]))
        else:
            unidos.append((inicio, fin))
    return unidos


def spans_protegidos(texto: str) -> list[tuple[int, int]]:
    """Datos indivisibles; reutiliza fecha, hora, moneda y códigos de voz."""
    spans = []
    for dato in PATRON_VOZ.finditer(texto):
        fin = dato.end()
        if dato.group("hora"):
            sufijo = re.match(r"\s+", texto[fin:])
            pareja = AM_PM.match(texto, fin + len(sufijo[0])) if sufijo else None
            if pareja:
                fin = pareja.end()
        spans.append((dato.start(), fin))
    for patron in (AM_PM, DATOS, SIGLA_CODIGO):
        spans.extend(m.span() for m in patron.finditer(texto))
    return _fusionar(spans)


def _tipo_linea(linea):
    if MARCADOR.match(linea):
        return "item"
    if linea.endswith(":"):
        return "encabezado"
    if linea.isupper() and not linea.rstrip(CIERRES).endswith(tuple(".!?…")):
        return "titulo"
    return "oracion"


def contar_guiones_ocr(texto: str) -> int:
    """Cuenta solo guiones recomponibles para el aviso, con la misma regla."""
    texto = texto.replace("\r\n", "\n").replace("\r", "\n")
    return sum(texto[m.start() - 1].islower() and texto[m.end()].islower()
               for m in GUION_OCR.finditer(texto))


def reflujo(texto: str) -> tuple[str, int]:
    """Recompone OCR y saltos duros; cuenta cada sustitución (también CRLF/CR)."""
    cambios = texto.count("\r") + contar_guiones_ocr(texto)
    texto = texto.replace("\r\n", "\n").replace("\r", "\n")
    original = texto
    texto = GUION_OCR.sub(lambda m: "" if original[m.start() - 1].islower()
                         and original[m.end()].islower() else m[0], texto)
    lineas = texto.split("\n")
    resultado = lineas[0]
    for anterior, siguiente in zip(lineas, lineas[1:]):
        previa, nueva = anterior.strip(), siguiente.strip()
        unir = (previa and nueva and _tipo_linea(previa) == "oracion"
                and _tipo_linea(nueva) == "oracion"
                and (nueva[0].islower() or not previa.rstrip(CIERRES).endswith(tuple(".!?…"))))
        cambios += bool(unir)
        resultado += (" " + siguiente.lstrip() if unir else "\n" + siguiente)
    return resultado, cambios


def _delimitadores_balanceados(texto):
    parejas = {"«": "»", "“": "”", "(": ")", "[": "]", '"': '"'}
    pila, spans = [], []
    for i, caracter in enumerate(texto):
        if pila and caracter == parejas[pila[-1][0]]:
            _, inicio = pila.pop()
            spans.append((inicio, i + 1))
        elif caracter in parejas:
            pila.append((caracter, i))
    # Solo se protegen parejas cerradas: un abridor huérfano no consume el resto.
    return _fusionar(spans)


def _dentro(posicion, spans):
    return any(inicio < posicion < fin for inicio, fin in spans)


def _unidad(texto, inicio, fin, tipo="oracion", dividida=False):
    while inicio < fin and texto[inicio].isspace():
        inicio += 1
    while fin > inicio and texto[fin - 1].isspace():
        fin -= 1
    return Unidad(texto[inicio:fin], inicio, fin, tipo, dividida)


def separar_parrafos_seguros(texto: str) -> list[Unidad]:
    """Conserva párrafos para el motor sin partir datos ni parejas balanceadas."""
    protegidos = spans_protegidos(texto) + _delimitadores_balanceados(texto)
    inicio, unidades = 0, []
    for separador in LINEA_EN_BLANCO.finditer(texto):
        if _dentro(separador.start(), protegidos):
            continue
        unidad = _unidad(texto, inicio, separador.start())
        if unidad.texto:
            unidades.append(unidad)
        inicio = separador.end()
    unidad = _unidad(texto, inicio, len(texto))
    if unidad.texto:
        unidades.append(unidad)
    return unidades


def _cortes_oracion(texto, protegidos, balanceados):
    for limite in FIN_ORACION.finditer(texto):
        fin = limite.end()
        if _dentro(fin, protegidos) or _dentro(fin, balanceados):
            continue
        antes = texto[:fin].rstrip(CIERRES)
        es_pareja = any(m.end() == len(antes) for m in AM_PM.finditer(antes))
        if not es_pareja and ABREVIATURA.search(antes):
            continue
        yield fin


def _estructura(texto, protegidos, balanceados):
    fronteras = {0, len(texto)}
    posicion = 0
    for linea in texto.splitlines(keepends=True):
        fin = posicion + len(linea)
        if not linea.strip() or _tipo_linea(linea.strip()) != "oracion":
            for corte in (posicion, fin):
                if not _dentro(corte, protegidos) and not _dentro(corte, balanceados):
                    fronteras.add(corte)
        posicion = fin
    limites = sorted(fronteras)
    for inicio, fin in zip(limites, limites[1:]):
        unidad = _unidad(texto, inicio, fin)
        if unidad.texto:
            tipo = _tipo_linea(unidad.texto)
            if (tipo == "oracion" and "\n" not in unidad.texto and "\r" not in unidad.texto
                    and len(unidad.texto) <= MAX_TITULO
                    and not unidad.texto.endswith(tuple(".!?…" + CIERRES))):
                tipo = "titulo"
            yield _unidad(texto, inicio, fin, tipo)


def _subdividir(texto, unidad, max_chars, protegidos, prioridades=(";:", ",")):
    """Corta por separadores seguros, sin reconstruir ni truncar el original."""
    if max_chars < 1:
        raise ValueError("max_chars debe ser positivo.")
    inicio, fin = unidad.inicio, unidad.fin
    dividida = fin - inicio > max_chars
    while fin - inicio > max_chars:
        hasta = inicio + max_chars
        # Solo separadores entre palabras; nunca un carácter arbitrario.
        candidatos = [inicio + m.start() for m in re.finditer(r"\s+", texto[inicio:fin])
                      if inicio < inicio + m.start() <= hasta
                      and not _dentro(inicio + m.start(), protegidos)]
        signos_permitidos = "".join(prioridades)
        candidatos.extend(i + 1 for i in range(inicio, min(hasta, fin))
                          if texto[i] in signos_permitidos and not _dentro(i + 1, protegidos))
        candidatos = sorted(set(candidatos))
        corte = 0
        for signos in prioridades:
            preferidos = [c for c in candidatos if texto[c - 1] in signos]
            if preferidos:
                corte = preferidos[-1]
                break
        corte = corte or (candidatos[-1] if candidatos else 0)
        if not corte:
            raise EntradaNoProcesable("Una palabra o código supera el límite del modelo. Revisa ese fragmento.")
        yield _unidad(texto, inicio, corte, unidad.tipo, True)
        inicio = corte
        while inicio < fin and texto[inicio].isspace():
            inicio += 1
    if inicio < fin:
        yield _unidad(texto, inicio, fin, unidad.tipo, dividida)


def separar_oraciones(texto: str, max_chars: int | None = None) -> list[Unidad]:
    """Límites estructurales y de oración sobre el original, con posiciones."""
    if max_chars is not None and max_chars < 1:
        raise ValueError("max_chars debe ser positivo.")
    protegidos = spans_protegidos(texto)
    balanceados = _delimitadores_balanceados(texto)
    cortes = list(_cortes_oracion(texto, protegidos, balanceados))
    unidades = []
    for bloque in _estructura(texto, protegidos, balanceados):
        inicio = bloque.inicio
        limites = ([c for c in cortes if inicio < c < bloque.fin]
                   if bloque.tipo == "oracion" else [])
        for fin in [*limites, bloque.fin]:
            unidad = _unidad(texto, inicio, fin, bloque.tipo)
            if unidad.texto:
                unidades.extend(_subdividir(texto, unidad, max_chars, protegidos)
                                if max_chars is not None else [unidad])
            inicio = fin
    return unidades


def fragmentar_citas(texto: str, max_chars: int = 320) -> list[Unidad]:
    """Citas literales: párrafo > oración > ;/: > coma > espacio."""
    if max_chars < 1:
        raise ValueError("max_chars debe ser positivo.")
    entero = _unidad(texto, 0, len(texto))
    if not entero.texto:
        return []
    if len(entero.texto) <= max_chars:
        return [entero]
    protegidos = spans_protegidos(texto)
    oraciones = [u.fin for u in separar_oraciones(texto)]
    parrafos = [m.start() for m in LINEA_EN_BLANCO.finditer(texto)
                if not _dentro(m.start(), protegidos)]
    resultado = []
    inicio = entero.inicio
    resto_dividido = False
    while entero.fin - inicio > max_chars:
        corte = 0
        for opciones in (parrafos, oraciones):
            validos = [c for c in opciones if inicio < c <= inicio + max_chars
                       and texto[inicio:c].strip() and not _dentro(c, protegidos)]
            if validos:
                corte = validos[-1]
                break
        if corte:
            resultado.append(_unidad(texto, inicio, corte, dividida=resto_dividido))
            resto_dividido = False
        else:
            # Una oración larga se subdivide aplicando las prioridades locales.
            primera = next(_subdividir(texto, _unidad(texto, inicio, entero.fin), max_chars, protegidos))
            resultado.append(primera)
            corte = primera.fin
            resto_dividido = True
        inicio = corte
        while inicio < entero.fin and texto[inicio].isspace():
            inicio += 1
    if inicio < entero.fin:
        resultado.append(_unidad(texto, inicio, entero.fin, dividida=resto_dividido))
    return resultado


def dividir_para_voz(texto, normalizar, max_chars=280) -> list[str]:
    """Segmenta antes de normalizar; empaqueta midiendo el texto normalizado."""
    if max_chars < 1:
        raise ValueError("max_chars debe ser positivo.")
    resultado, actual = [], ""
    for unidad in separar_oraciones(texto):
        normalizado = normalizar(unidad.texto).strip()
        if not normalizado:
            continue
        partes = list(_subdividir(normalizado, _unidad(normalizado, 0, len(normalizado)),
                                  max_chars, spans_protegidos(normalizado), prioridades=(",",)))
        for parte in partes:
            candidato = f"{actual} {parte.texto}".strip()
            if len(candidato) > max_chars:
                if actual:
                    resultado.append(actual)
                actual = parte.texto
            else:
                actual = candidato
    if actual:
        resultado.append(actual)
    return resultado


class Bloque(TypedDict):
    id: str
    etiqueta: str
    texto: str


@dataclass(frozen=True)
class Fragmento:
    texto: str
    etiqueta: str | None = None


def segmentar_parrafos(texto: str) -> list[Fragmento]:
    """Prepara párrafos y títulos, aún sin imponer un máximo de bloques."""
    texto = texto.replace("\r\n", "\n").replace("\r", "\n").strip()
    texto = SEPARADOR.sub("\n\n", texto)
    if not texto:
        return []
    parrafos = texto.split("\n\n")
    fragmentos = []
    indice = 0
    while indice < len(parrafos):
        parrafo = parrafos[indice]
        titulo = parrafo.strip()
        if (indice + 1 < len(parrafos) and "\n" not in titulo
                and len(titulo) <= MAX_TITULO and not titulo.endswith(".")):
            fragmentos.append(Fragmento(parrafo + "\n\n" + parrafos[indice + 1], titulo))
            indice += 2
        else:
            fragmentos.append(Fragmento(parrafo))
            indice += 1

    indice = 0
    while len(fragmentos) > 1 and indice < len(fragmentos):
        if len(fragmentos[indice].texto.strip()) < MIN_PARRAFO:
            vecino = indice if indice + 1 < len(fragmentos) else indice - 1
            fragmentos[vecino:vecino + 2] = [_unir(fragmentos[vecino], fragmentos[vecino + 1])]
            indice = max(0, vecino - 1)
        else:
            indice += 1
    return fragmentos


def _unir(primero: Fragmento, segundo: Fragmento) -> Fragmento:
    # El título del comienzo describe mejor un grupo que uno situado en medio.
    return Fragmento(primero.texto + "\n\n" + segundo.texto, primero.etiqueta)


def segmentar_texto_extraido(texto: str) -> list[Fragmento]:
    """Aprovecha los párrafos de PDF y OCR, con cortes naturales si faltan saltos."""
    fragmentos = []
    for fragmento in segmentar_parrafos(texto):
        contenido = fragmento.texto
        if len(contenido) <= LONGITUD_ORIENTATIVA_BLOQUE:
            fragmentos.append(fragmento)
            continue

        unidades = separar_oraciones(contenido)
        inicio = 0
        for actual, siguiente in zip(unidades, unidades[1:]):
            if actual.tipo in {"titulo", "encabezado"}:
                continue
            if (siguiente.fin - inicio > LONGITUD_ORIENTATIVA_BLOQUE
                    and actual.fin - inicio >= MIN_PARRAFO
                    and len(contenido) - siguiente.inicio >= MIN_PARRAFO):
                fragmentos.append(Fragmento(contenido[inicio:actual.fin], fragmento.etiqueta if inicio == 0 else None))
                inicio = siguiente.inicio
        fragmentos.append(Fragmento(contenido[inicio:], fragmento.etiqueta if inicio == 0 else None))
    return fragmentos


def agrupar_fragmentos(
    fragmentos: list[Fragmento], prefijo: str = "documento", max_bloques: int = MAX_BLOQUES_REVISION,
    *, etiqueta_origen: str | None = None,
) -> tuple[list[Bloque], bool]:
    """Agrupa vecinos sin reordenar; indica si fue necesario aplicar el máximo.

    DOCX aporta sus tablas como fragmentos con etiqueta propia. Si hay más de
    diez fragmentos, también pueden unirse a un vecino, conservando todo el texto.
    """
    if max_bloques < 1:
        raise ValueError("max_bloques debe ser positivo.")
    pendientes = [fragmento for fragmento in fragmentos if fragmento.texto.strip()]
    agrupados = len(pendientes) > max_bloques
    # Reparto contiguo en grupos de tamaño semejante, sin bucles cuadráticos.
    cantidad = min(len(pendientes), max_bloques)
    bloques: list[Bloque] = []
    for indice in range(cantidad):
        inicio = indice * len(pendientes) // cantidad
        fin = (indice + 1) * len(pendientes) // cantidad
        grupo = pendientes[inicio:fin]
        etiqueta = grupo[0].etiqueta or f"Párrafo {indice + 1}"
        if etiqueta_origen:
            etiqueta = etiqueta_origen if cantidad == 1 else f"{etiqueta_origen} · Bloque {indice + 1}"
        if len(etiqueta) > MAX_ETIQUETA:
            etiqueta = etiqueta[:MAX_ETIQUETA - 1].rstrip() + "…"
        bloques.append({
            "id": prefijo if cantidad == 1 else f"{prefijo}-{indice + 1}",
            "etiqueta": etiqueta,
            "texto": "\n\n".join(fragmento.texto for fragmento in grupo).strip(),
        })
    return bloques, agrupados


def construir_bloques(texto: str, prefijo: str = "documento", max_bloques: int = MAX_BLOQUES_REVISION) -> list[Bloque]:
    """Devuelve bloques ordenados con ids únicos; un solo bloque conserva el id."""
    return agrupar_fragmentos(segmentar_parrafos(texto), prefijo, max_bloques)[0]
