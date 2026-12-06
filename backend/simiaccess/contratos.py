"""Tipos y límites del flujo de SimiAccess."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from .documentos import MAX_EXTRACTED_CHARACTERS
from .segmentacion import MAX_BLOQUES_REVISION

TextoSeccion = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=320)]
TextoQuechua = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=640)]
IdBloque = Annotated[str, StringConstraints(min_length=1, max_length=40, pattern=r"^[a-z0-9-]+$")]
MAX_SECCIONES = 6
MAX_CITA = 320


class Solicitud(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class BloqueRevisado(Solicitud):
    id: IdBloque
    texto: Annotated[
        str, StringConstraints(strip_whitespace=True, max_length=MAX_EXTRACTED_CHARACTERS)
    ]


class SolicitudExplicacion(Solicitud):
    consentimiento: bool
    bloques: list[BloqueRevisado] = Field(min_length=1, max_length=MAX_BLOQUES_REVISION)

    @model_validator(mode="after")
    def validar_bloques(self):
        if len({bloque.id for bloque in self.bloques}) != len(self.bloques):
            raise ValueError("Los identificadores de bloque deben ser únicos.")
        if not 1 <= sum(len(bloque.texto) for bloque in self.bloques) <= MAX_EXTRACTED_CHARACTERS:
            raise ValueError("Envía entre 1 y 20 000 caracteres de texto revisado.")
        return self


class Fuente(Solicitud):
    bloque_id: IdBloque
    cita: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_CITA)]


class Seccion(Solicitud):
    tipo: Literal["resumen", "dato", "paso"]
    texto: TextoSeccion
    fuente: Fuente


class Explicacion(Solicitud):
    secciones: list[Seccion] = Field(min_length=1, max_length=MAX_SECCIONES)

    @model_validator(mode="after")
    def validar_resumen(self):
        if self.secciones[0].tipo != "resumen" or any(
            seccion.tipo == "resumen" for seccion in self.secciones[1:]
        ):
            raise ValueError("La primera sección debe ser el único resumen.")
        return self


class SolicitudTraduccion(Solicitud):
    secciones: list[TextoSeccion] = Field(min_length=1, max_length=MAX_SECCIONES)


class SolicitudAudio(Solicitud):
    secciones: list[TextoQuechua] = Field(min_length=1, max_length=MAX_SECCIONES)
