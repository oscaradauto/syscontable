
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


class EmpresaBase(BaseModel):
    ruc: str = Field(
        description="RUC de 11 dígitos"
    )

    razon_social: str = Field(
        min_length=1,
        max_length=200
    )

    nombre_comercial: str | None = Field(
        default=None,
        max_length=200
    )

    direccion: str | None = Field(
        default=None,
        max_length=250
    )

    email: EmailStr | None = None

    telefono: str | None = Field(
        default=None,
        max_length=20
    )

    @field_validator("ruc", mode="before")
    @classmethod
    def validar_ruc(cls, value: str) -> str:

        if not isinstance(value, str):
            raise ValueError("El RUC debe ser un texto de 11 dígitos.")

        value = value.strip()

        if not value.isdigit():
            raise ValueError("El RUC debe contener solamente números.")

        if len(value) != 11:
            raise ValueError("El RUC debe tener exactamente 11 dígitos.")

        return value

    @field_validator("razon_social")
    @classmethod
    def validar_razon_social(cls, value: str) -> str:
        value = value.strip()

        if not value:
            raise ValueError("La razón social es obligatoria.")

        return value

    @field_validator(
        "nombre_comercial",
        "direccion",
        "telefono"
    )
    @classmethod
    def limpiar_campos_opcionales(
        cls,
        value: str | None
    ) -> str | None:
        if value is None:
            return None

        return value.strip() or None


class EmpresaCreate(EmpresaBase):
    """Datos necesarios para registrar una empresa."""
    pass


class EmpresaUpdate(EmpresaBase):
    """Datos necesarios para actualizar una empresa."""
    pass


class EmpresaResponse(EmpresaBase):
    """Datos que devolverá la API."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    activo: bool
    fecha_creacion: datetime
    fecha_actualizacion: datetime
