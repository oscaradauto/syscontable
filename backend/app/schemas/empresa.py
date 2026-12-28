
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

    nombre_comercial: str = Field(
        min_length=1,
        max_length=200,
        description="Nombre comercial de la empresa"
    )

    direccion: str = Field(
        min_length=1,
        max_length=250,
        description="Dirección de la empresa"
    )

    email: EmailStr = Field(
        description="Correo electrónico de la empresa"
    )

    telefono: str = Field(
        min_length=1,
        max_length=20,
        description="Teléfono de la empresa"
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
        "razon_social",
        "nombre_comercial",
        "direccion",
        "telefono",
        mode="before"
    )
    @classmethod
    def validar_textos_obligatorios(cls, value: str) -> str:
        if not isinstance(value, str) or not value.strip():
            raise ValueError("Este campo es obligatorio.")

        return value.strip()

    @field_validator("email", mode="before")
    @classmethod
    def validar_email_obligatorio(cls, value: str) -> str:
        if not isinstance(value, str) or not value.strip():
            raise ValueError("El correo electrónico es obligatorio.")

        return value.strip()


class EmpresaCreate(EmpresaBase):
    """Datos necesarios para registrar una empresa."""
    pass


class EmpresaUpdate(EmpresaBase):
    """Datos necesarios para actualizar una empresa."""
    pass


class EmpresaResponse(EmpresaBase):
    """Datos que devolverá la API."""

    model_config = ConfigDict(from_attributes=True)

    # Los registros antiguos pueden tener estos datos vacíos.
    # La obligatoriedad se aplica al crear y actualizar empresas.
    nombre_comercial: str | None = None
    direccion: str | None = None
    email: EmailStr | None = None
    telefono: str | None = None

    id: int
    activo: bool
    fecha_creacion: datetime
    fecha_actualizacion: datetime
