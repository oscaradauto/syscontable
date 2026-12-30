from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

from backend.app.core.cpe import (
    validar_ruc, validar_tipo, validar_serie, validar_numero, validar_fecha, validar_monto,
)


class SunatConnectionTestInput(BaseModel):
    servicio: Literal["sire", "gre"]
    usuario_sol: SecretStr = Field(min_length=1)
    clave_sol: SecretStr = Field(min_length=1)
    client_secret: SecretStr = Field(min_length=1)

    @field_validator("usuario_sol")
    @classmethod
    def validar_usuario_sol(cls, value: SecretStr) -> SecretStr:
        usuario = value.get_secret_value().strip()
        if not usuario or any(character.isspace() for character in usuario):
            raise ValueError("El Usuario SOL es obligatorio y no debe contener espacios.")
        return SecretStr(usuario)

    @field_validator("clave_sol")
    @classmethod
    def validar_clave_sol(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().strip():
            raise ValueError("La Clave SOL es obligatoria.")
        return value

    @field_validator("client_secret")
    @classmethod
    def validar_client_secret(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().strip():
            raise ValueError("El Client Secret no debe estar vacío.")
        return value


class SunatConnectionTestResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    estado: Literal["conectado"]
    servicio: str
    ambiente: str
    tipo_token: str
    vigencia_segundos: int
    mensaje: str


class SunatCpeConfigInput(BaseModel):
    """Par de credenciales emitido específicamente para clientesextranet."""
    model_config = ConfigDict(extra="forbid")
    client_id: str = Field(min_length=1, max_length=100)
    client_secret: SecretStr = Field(min_length=1, max_length=512)

    @field_validator("client_id")
    @classmethod
    def validar_id_cpe(cls, value: str) -> str:
        value = value.strip()
        try:
            if str(UUID(value)) != value.lower():
                raise ValueError
        except (ValueError, TypeError):
            raise ValueError("El Client ID CPE debe tener formato UUID válido.") from None
        return value.lower()

    @field_validator("client_secret")
    @classmethod
    def validar_secreto_cpe(cls, value: SecretStr) -> SecretStr:
        secret = value.get_secret_value()
        if not secret or any(not 33 <= ord(c) <= 126 for c in secret):
            raise ValueError("El Client Secret CPE debe estar completo y no contener espacios.")
        return value


class SunatCpeConfigResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    configurada: bool
    client_id: str | None = None


class SunatCpeValidationInput(BaseModel):
    """Datos de un comprobante electrónico; el monto es obligatorio."""
    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    num_ruc: str = Field(alias="numRuc")
    cod_comp: str = Field(alias="codComp")
    numero_serie: str = Field(alias="numeroSerie")
    numero: int
    fecha_emision: str = Field(alias="fechaEmision")
    monto: str

    _ruc = field_validator("num_ruc", mode="before")(validar_ruc)
    _tipo = field_validator("cod_comp", mode="before")(validar_tipo)
    _serie = field_validator("numero_serie", mode="before")(validar_serie)
    _numero = field_validator("numero", mode="before")(validar_numero)
    _fecha = field_validator("fecha_emision", mode="before")(validar_fecha)
    _monto = field_validator("monto", mode="before")(validar_monto)
