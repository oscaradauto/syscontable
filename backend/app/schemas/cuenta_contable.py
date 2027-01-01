from pydantic import BaseModel, ConfigDict, Field
from typing import Annotated

Codigo = Annotated[str, Field(pattern=r"^[0-9]{2,12}$")]


class CuentaDatos(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)
    codigo: Codigo
    nombre: str = Field(min_length=1, max_length=200)
    imputable: bool
    activa: bool = True


class CuentasLote(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cuentas: list[CuentaDatos] = Field(min_length=1, max_length=5000)


class VaciarPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    cuentas: list[CuentaDatos] = Field(min_length=1, max_length=5000)


class DocumentoCuenta(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)
    tipo: str = Field(max_length=2)
    serie: str = Field(max_length=20)
    numero: str = Field(max_length=20)
    tipo_documento: str = Field(default="", max_length=2)
    contraparte: str = Field(default="", max_length=15)
    numero_final: str = Field(default="", max_length=20)


class AsignarCuenta(BaseModel):
    model_config = ConfigDict(extra="forbid")
    documentos: list[DocumentoCuenta] = Field(min_length=1, max_length=500)
    cuenta: Codigo | None  # null elimina la clasificación, no el comprobante
