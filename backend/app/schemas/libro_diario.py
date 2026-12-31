"""Parámetros explícitos para propuestas de asientos ordinarios."""
from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Codigo = Annotated[str, Field(pattern=r"^[0-9]{2,12}$")]
Huella = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class DiarioPreparar(BaseModel):
    model_config = ConfigDict(extra="forbid")
    libro: Literal["rce", "rvie"]
    cuenta_contrapartida: Codigo
    cuenta_igv: Codigo | None = None
    # None: fecha de emisión solo cuando pertenece al período elegido.
    fecha_contable: date | None = None


class AsientoSeleccion(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    comprobante_id: int = Field(gt=0)
    huella: Huella


class DiarioConfirmar(DiarioPreparar):
    seleccion: list[AsientoSeleccion] = Field(min_length=1, max_length=500)
    confirmado: Literal[True]

    @model_validator(mode="after")
    def validar_seleccion(self):
        ids = [item.comprobante_id for item in self.seleccion]
        if len(ids) != len(set(ids)):
            raise ValueError("No repitas comprobantes en la selección.")
        return self
