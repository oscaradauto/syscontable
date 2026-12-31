from datetime import date

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.models.comprobante import Comprobante
from backend.app.models.empresa import Empresa
from backend.app.repositories.comprobante_repository import ComprobanteRepository
from backend.app.schemas.comprobante import ComprobanteBase, ComprobanteCreate


class ConflictError(Exception):
    """Conflicto con el estado actual o una restricción de unicidad."""


class ComprobanteService:
    """Reglas de negocio para registrar y administrar comprobantes."""

    ESTADOS_EDITABLES = {"REGISTRADO", "OBSERVADO"}

    def __init__(self, db: Session):
        self.db = db
        self.repository = ComprobanteRepository(db)

    def _validar_empresa(self, empresa_id: int, exigir_activa: bool = False) -> Empresa:
        empresa = self.db.get(Empresa, empresa_id)
        if empresa is None:
            raise LookupError("No se encontró la empresa solicitada.")
        if exigir_activa and not empresa.activo:
            raise ValueError("No se pueden registrar comprobantes en una empresa inactiva.")
        return empresa

    def get_all(
        self,
        empresa_id: int,
        skip: int = 0,
        limit: int = 100,
        tipo_operacion: str | None = None,
        estado: str | None = None,
        fecha_desde: date | None = None,
        fecha_hasta: date | None = None,
    ) -> list[Comprobante]:
        self._validar_empresa(empresa_id)
        if skip < 0:
            raise ValueError("El desplazamiento no puede ser negativo.")
        if limit < 1 or limit > 500:
            raise ValueError("El límite debe estar entre 1 y 500.")
        if tipo_operacion is not None and tipo_operacion not in {"VENTA", "COMPRA"}:
            raise ValueError("El tipo de operación debe ser VENTA o COMPRA.")
        if estado is not None and estado not in {
            "REGISTRADO", "VALIDADO", "OBSERVADO", "CONCILIADO"
        }:
            raise ValueError("El estado del comprobante no es válido.")
        if fecha_desde and fecha_hasta and fecha_desde > fecha_hasta:
            raise ValueError("La fecha desde no puede ser posterior a la fecha hasta.")

        return self.repository.get_all(
            empresa_id=empresa_id,
            skip=skip,
            limit=limit,
            tipo_operacion=tipo_operacion,
            estado=estado,
            fecha_desde=fecha_desde,
            fecha_hasta=fecha_hasta,
        )

    def get_by_id(self, empresa_id: int, comprobante_id: int) -> Comprobante:
        self._validar_empresa(empresa_id)
        comprobante = self.repository.get_by_id(empresa_id, comprobante_id)
        if comprobante is None:
            raise LookupError("No se encontró el comprobante solicitado.")
        return comprobante

    def create(self, empresa_id: int, datos: ComprobanteCreate) -> Comprobante:
        self._validar_empresa(empresa_id, exigir_activa=True)
        comprobante = Comprobante(
            empresa_id=empresa_id,
            **datos.model_dump(),
            estado="REGISTRADO",
        )
        try:
            self.repository.create(comprobante)
            self.db.commit()
            self.db.refresh(comprobante)
            return comprobante
        except IntegrityError as error:
            self.db.rollback()
            raise ConflictError(
                "Ya existe un comprobante con el mismo tipo, serie y número para esta empresa y operación."
            ) from error
        except Exception:
            self.db.rollback()
            raise

    def update(
        self,
        empresa_id: int,
        comprobante_id: int,
        cambios: dict,
    ) -> Comprobante:
        self._validar_empresa(empresa_id, exigir_activa=True)
        comprobante = self.repository.get_by_id(empresa_id, comprobante_id, bloquear=True)
        if comprobante is None:
            raise LookupError("No se encontró el comprobante solicitado.")
        if self.repository.tiene_asiento(empresa_id, comprobante_id):
            raise ConflictError("El comprobante ya tiene un asiento registrado; no se puede modificar ni eliminar. Requiere ajuste contable.")
        if comprobante.estado not in self.ESTADOS_EDITABLES:
            raise ConflictError(
                "Solo se pueden modificar comprobantes en estado REGISTRADO u OBSERVADO."
            )

        # Validar el documento completo después de combinar los cambios parciales.
        datos_actuales = {
            campo: getattr(comprobante, campo, None)
            for campo in ComprobanteBase.model_fields
        }
        # Una edición de datos contables invalida la confirmación anterior,
        # salvo que la solicitud incluya un nuevo perfil explícito.
        if "datos_sire" not in cambios and any(
            k != "datos_sire" and datos_actuales.get(k) != v for k, v in cambios.items()
        ):
            datos_actuales["datos_sire"] = None
        datos_actuales.update(cambios)
        datos_actuales["origen"] = "MANUAL" if comprobante.origen == "SIRE" else comprobante.origen
        datos_actuales["archivo_origen"] = comprobante.archivo_origen
        datos_validados = ComprobanteCreate.model_validate(datos_actuales)

        for campo, valor in datos_validados.model_dump().items():
            if campo != "origen" or comprobante.origen != "SIRE":
                setattr(comprobante, campo, valor)

        try:
            self.repository.update(comprobante)
            self.db.commit()
            self.db.refresh(comprobante)
            return comprobante
        except IntegrityError as error:
            self.db.rollback()
            raise ConflictError(
                "La actualización genera un comprobante duplicado para esta empresa y operación."
            ) from error
        except Exception:
            self.db.rollback()
            raise

    def delete(self, empresa_id: int, comprobante_id: int) -> None:
        self._validar_empresa(empresa_id, exigir_activa=True)
        comprobante = self.repository.get_by_id(empresa_id, comprobante_id, bloquear=True)
        if comprobante is None:
            raise LookupError("No se encontró el comprobante solicitado.")
        if self.repository.tiene_asiento(empresa_id, comprobante_id):
            raise ConflictError("El comprobante ya tiene un asiento registrado; no se puede modificar ni eliminar. Requiere ajuste contable.")
        if comprobante.estado not in self.ESTADOS_EDITABLES:
            raise ConflictError(
                "No se puede eliminar un comprobante validado o conciliado."
            )

        try:
            self.repository.delete(comprobante)
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
