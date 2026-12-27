from typing import Literal

from pydantic import BaseModel, ConfigDict


class SunatConnectionTestInput(BaseModel):
    servicio: Literal["sire", "gre", "consulta_cpe"]


class SunatConnectionTestResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    estado: Literal["conectado"]
    servicio: str
    ambiente: str
    tipo_token: str
    vigencia_segundos: int
    mensaje: str
