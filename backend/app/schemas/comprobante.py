from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


TIPOS_NOTA = {"07", "08", "87", "88"}


class DatosSire(BaseModel):
    """Perfil explícito, solo para el subconjunto ordinario de los anexos SIRE."""
    model_config = ConfigDict(extra="forbid")
    forma_emision: Literal["FISICO", "ELECTRONICO"]
    confirmado: Literal[True]
    destino_rce: Literal["DG", "DGNG", "DNG"] | None = None
    clasificacion_rce: Literal["NO_APLICA", "1", "2", "3", "4", "5"] | None = None


class ComprobanteBase(BaseModel):
    """Datos comunes de un comprobante de compra o venta."""

    tipo_operacion: str = Field(min_length=5, max_length=6)
    tipo_comprobante: str = Field(min_length=2, max_length=2)
    serie: str = Field(min_length=1, max_length=20)
    numero: str = Field(min_length=1, max_length=20)
    tipo_comprobante_modificado: str | None = Field(default=None, min_length=2, max_length=2)
    serie_modificada: str | None = Field(default=None, min_length=1, max_length=20)
    numero_modificado: str | None = Field(default=None, min_length=1, max_length=20)
    fecha_emision_modificada: date | None = None
    tipo_documento_contraparte: str | None = Field(default=None, min_length=1, max_length=2)
    numero_documento_contraparte: str = Field(min_length=1, max_length=15)
    razon_social_contraparte: str = Field(min_length=1, max_length=200)
    periodo_tributario: str | None = Field(default=None, pattern=r"^[1-9][0-9]{3}(0[1-9]|1[0-2])$")
    datos_sire: DatosSire | None = None
    fecha_emision: date
    fecha_vencimiento: date | None = None
    codigo_moneda: str = Field(default="PEN", min_length=3, max_length=3)
    tipo_cambio: Decimal | None = Field(default=None, gt=Decimal("0"), max_digits=14, decimal_places=6)

    # Se permiten importes negativos para notas de crédito y ajustes.
    base_gravada: Decimal = Field(default=Decimal("0.00"), max_digits=14, decimal_places=2)
    base_exonerada: Decimal = Field(default=Decimal("0.00"), max_digits=14, decimal_places=2)
    base_inafecta: Decimal = Field(default=Decimal("0.00"), max_digits=14, decimal_places=2)
    igv: Decimal = Field(default=Decimal("0.00"), max_digits=14, decimal_places=2)
    isc: Decimal = Field(default=Decimal("0.00"), max_digits=14, decimal_places=2)
    otros_tributos: Decimal = Field(default=Decimal("0.00"), max_digits=14, decimal_places=2)
    otros_cargos: Decimal = Field(default=Decimal("0.00"), max_digits=14, decimal_places=2)
    importe_total: Decimal = Field(max_digits=14, decimal_places=2)

    @field_validator(
        "tipo_operacion", "tipo_comprobante", "serie", "numero",
        "tipo_comprobante_modificado", "serie_modificada", "numero_modificado",
        "tipo_documento_contraparte", "numero_documento_contraparte",
        "razon_social_contraparte", "codigo_moneda",
        mode="before",
    )
    @classmethod
    def limpiar_textos(cls, value):
        if value is None:
            return value
        if not isinstance(value, str):
            raise ValueError("El dato debe ser un texto válido.")
        return value.strip()

    @field_validator("tipo_operacion")
    @classmethod
    def validar_tipo_operacion(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.upper()
        if value not in {"VENTA", "COMPRA"}:
            raise ValueError("El tipo de operación debe ser VENTA o COMPRA.")
        return value

    @field_validator("tipo_comprobante", "tipo_comprobante_modificado")
    @classmethod
    def validar_codigo_comprobante(cls, value: str | None) -> str | None:
        if value is not None and (len(value) != 2 or not value.isdigit()):
            raise ValueError("El tipo de comprobante debe contener dos dígitos.")
        return value

    @field_validator("codigo_moneda")
    @classmethod
    def validar_moneda(cls, value: str | None) -> str | None:
        if value is None:
            raise ValueError("El código de moneda es obligatorio.")
        value = value.upper()
        if len(value) != 3 or not value.isalpha():
            raise ValueError("El código de moneda debe contener tres letras.")
        return value

    @field_validator("fecha_vencimiento")
    @classmethod
    def validar_fecha_vencimiento(cls, value, info):
        fecha_emision = info.data.get("fecha_emision")
        if value is not None and fecha_emision is not None and value < fecha_emision:
            raise ValueError("La fecha de vencimiento no puede ser anterior a la emisión.")
        return value

    @model_validator(mode="after")
    def validar_reglas_comprobante(self):
        if self.periodo_tributario is not None and self.periodo_tributario < self.fecha_emision.strftime("%Y%m"):
            raise ValueError("El período tributario no puede ser anterior a la emisión.")
        if self.datos_sire:
            perfil = self.datos_sire
            if self.tipo_operacion == "COMPRA" and (perfil.destino_rce is None or perfil.clasificacion_rce is None):
                raise ValueError("Indica el destino y la clasificación de la compra para SIRE.")
            if self.tipo_operacion == "VENTA" and (perfil.destino_rce is not None or perfil.clasificacion_rce is not None):
                raise ValueError("El perfil de venta no admite datos de compras.")
        referencias = (
            self.tipo_comprobante_modificado,
            self.serie_modificada,
            self.numero_modificado,
            self.fecha_emision_modificada,
        )
        if any(valor is not None for valor in referencias) and not all(
            valor is not None for valor in referencias
        ):
            raise ValueError("Debes completar todos los datos del comprobante original.")
        if self.tipo_comprobante in TIPOS_NOTA and not all(
            valor is not None for valor in referencias
        ):
            raise ValueError("Las notas de crédito y débito deben indicar el comprobante original.")
        if self.codigo_moneda != "PEN" and self.tipo_cambio is None:
            raise ValueError("El tipo de cambio es obligatorio cuando la moneda no es PEN.")
        if self.tipo_documento_contraparte == "6":
            if not self.numero_documento_contraparte.isdigit() or len(self.numero_documento_contraparte) != 11:
                raise ValueError("El RUC de la contraparte debe tener 11 dígitos.")
        if self.tipo_documento_contraparte == "1":
            if not self.numero_documento_contraparte.isdigit() or len(self.numero_documento_contraparte) != 8:
                raise ValueError("El DNI de la contraparte debe tener 8 dígitos.")
        return self


class ComprobanteCreate(ComprobanteBase):
    """Datos necesarios para registrar un comprobante."""

    origen: str = "MANUAL"
    archivo_origen: str | None = Field(default=None, max_length=255)

    @field_validator("origen")
    @classmethod
    def validar_origen(cls, value: str) -> str:
        if not isinstance(value, str):
            raise ValueError("El origen debe ser MANUAL, EXCEL, CSV o XML.")
        value = value.strip().upper()
        if value not in {"MANUAL", "EXCEL", "CSV", "XML"}:
            raise ValueError("El origen debe ser MANUAL, EXCEL, CSV o XML.")
        return value


class ComprobanteUpdate(ComprobanteBase):
    """Actualización parcial; las reglas cruzadas se validan al combinar con el registro."""

    tipo_operacion: str | None = None
    tipo_comprobante: str | None = None
    serie: str | None = None
    numero: str | None = None
    numero_documento_contraparte: str | None = None
    razon_social_contraparte: str | None = None
    fecha_emision: date | None = None
    importe_total: Decimal | None = None
    base_gravada: Decimal | None = Field(default=None, max_digits=14, decimal_places=2)
    base_exonerada: Decimal | None = Field(default=None, max_digits=14, decimal_places=2)
    base_inafecta: Decimal | None = Field(default=None, max_digits=14, decimal_places=2)
    igv: Decimal | None = Field(default=None, max_digits=14, decimal_places=2)
    isc: Decimal | None = Field(default=None, max_digits=14, decimal_places=2)
    otros_tributos: Decimal | None = Field(default=None, max_digits=14, decimal_places=2)
    otros_cargos: Decimal | None = Field(default=None, max_digits=14, decimal_places=2)

    @model_validator(mode="after")
    def validar_reglas_comprobante(self):
        # La validación completa se realiza al combinar los cambios con el registro actual.
        return self

    @model_validator(mode="after")
    def validar_cambios(self):
        if not self.model_fields_set:
            raise ValueError("Debes enviar al menos un campo para actualizar.")
        return self


class ComprobanteResponse(ComprobanteBase):
    """Representación de un comprobante almacenado."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    empresa_id: int
    origen: str
    archivo_origen: str | None
    estado: str
    fecha_creacion: datetime
    fecha_actualizacion: datetime
