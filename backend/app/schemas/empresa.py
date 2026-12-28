from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


class EmpresaBase(BaseModel):
    """Campos comunes para representar una empresa existente."""

    ruc: str = Field(description="RUC de 11 dígitos")
    razon_social: str
    nombre_comercial: str | None = None
    direccion: str | None = None
    email: EmailStr | None = None
    telefono: str | None = None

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


class EmpresaCreate(EmpresaBase):
    """Datos necesarios para registrar una empresa: todos obligatorios."""

    razon_social: str = Field(min_length=1, max_length=200)
    nombre_comercial: str = Field(min_length=1, max_length=200)
    direccion: str = Field(min_length=1, max_length=250)
    email: EmailStr
    telefono: str = Field(min_length=1, max_length=20)

    @field_validator(
        "razon_social",
        "nombre_comercial",
        "direccion",
        "telefono",
        mode="before",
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


class EmpresaUpdate(EmpresaCreate):
    """Para actualizar una empresa también se exigen todos los campos."""
    pass


class EmpresaResponse(EmpresaBase):
    """Respuesta compatible con empresas registradas anteriormente."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    activo: bool
    fecha_creacion: datetime
    fecha_actualizacion: datetime
