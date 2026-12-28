from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator


class EmpresaSunatConfigInput(BaseModel):
    client_id: str = Field(min_length=1, max_length=100)
    usuario_sol: SecretStr | None = None
    clave_sol: SecretStr | None = None
    client_secret: SecretStr | None = None
    ambiente: Literal["beta", "produccion"] = "produccion"

    @field_validator("client_id")
    @classmethod
    def limpiar_client_id(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("El identificador de aplicación es obligatorio.")
        return value


class EmpresaSunatConfigResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    empresa_id: int
    client_id: str
    ambiente: str
    activo: bool
    credenciales_configuradas: bool = True
    fecha_creacion: datetime
    fecha_actualizacion: datetime
