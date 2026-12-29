from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator


class SunatConnectionTestInput(BaseModel):
    servicio: Literal["sire", "gre", "consulta_cpe"]
    usuario_sol: SecretStr = Field(min_length=1)
    clave_sol: SecretStr = Field(min_length=1)
    # Opcional para compatibilidad con clientes antiguos; por defecto se usa el cifrado guardado.
    client_secret: SecretStr | None = Field(default=None, min_length=1)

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
    def validar_client_secret(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and not value.get_secret_value().strip():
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


class SunatCpeValidationInput(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    num_ruc: str = Field(alias="numRuc", min_length=11, max_length=11, pattern=r"^[0-9]{11}$")
    cod_comp: str = Field(alias="codComp", min_length=2, max_length=2)
    numero_serie: str = Field(alias="numeroSerie", min_length=4, max_length=4)
    numero: int = Field(gt=0, le=99999999)
    fecha_emision: str = Field(alias="fechaEmision", min_length=10, max_length=10)
    monto: float | None = Field(default=None, ge=0)

    @field_validator("fecha_emision")
    @classmethod
    def validar_fecha_emision(cls, value: str) -> str:
        try:
            datetime.strptime(value, "%d/%m/%Y")
        except ValueError as error:
            raise ValueError("La fecha de emisión debe tener el formato dd/mm/aaaa.") from error
        return value
