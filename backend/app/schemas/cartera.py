"""Solicitudes de confirmación explícita, con protección de duplicados."""
from datetime import date
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator
from backend.app.schemas.libro_diario import Codigo


class Confirmacion(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    fecha: date
    referencia: str = Field(min_length=1, max_length=120)
    version: int = Field(ge=0, strict=True)
    solicitud: UUID
    confirmado: Literal[True]

    @field_validator("referencia")
    @classmethod
    def referencia_valida(cls, value):
        if any(ord(c) < 32 or ord(c) == 127 for c in value):
            raise ValueError("Referencia no válida.")
        return value


class RegistrarCartera(Confirmacion):
    importe: Decimal = Field(gt=0, max_digits=14, decimal_places=2, allow_inf_nan=False)
    cuenta_efectivo: Codigo


class RevertirCartera(Confirmacion):
    pass
