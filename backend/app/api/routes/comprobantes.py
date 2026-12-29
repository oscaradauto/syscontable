from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import ValidationError
from sqlalchemy.orm import Session

from backend.app.core.database import get_db
from backend.app.schemas.comprobante import (
    ComprobanteCreate,
    ComprobanteResponse,
    ComprobanteUpdate,
)
from backend.app.services.comprobante_service import (
    ComprobanteService,
    ConflictError,
)


router = APIRouter()


@router.post(
    "/{empresa_id}/comprobantes",
    response_model=ComprobanteResponse,
    status_code=status.HTTP_201_CREATED,
)
def crear_comprobante(
    empresa_id: int,
    datos: ComprobanteCreate,
    db: Session = Depends(get_db),
):
    service = ComprobanteService(db)
    try:
        return service.create(empresa_id, datos)
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except ConflictError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@router.get(
    "/{empresa_id}/comprobantes",
    response_model=list[ComprobanteResponse],
)
def listar_comprobantes(
    empresa_id: int,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
    tipo_operacion: str | None = Query(default=None, pattern="^(VENTA|COMPRA)$"),
    estado: str | None = Query(
        default=None,
        pattern="^(REGISTRADO|VALIDADO|OBSERVADO|CONCILIADO)$",
    ),
    fecha_desde: date | None = None,
    fecha_hasta: date | None = None,
    db: Session = Depends(get_db),
):
    service = ComprobanteService(db)
    try:
        return service.get_all(
            empresa_id=empresa_id,
            skip=skip,
            limit=limit,
            tipo_operacion=tipo_operacion,
            estado=estado,
            fecha_desde=fecha_desde,
            fecha_hasta=fecha_hasta,
        )
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.get(
    "/{empresa_id}/comprobantes/{comprobante_id}",
    response_model=ComprobanteResponse,
)
def obtener_comprobante(
    empresa_id: int,
    comprobante_id: int,
    db: Session = Depends(get_db),
):
    service = ComprobanteService(db)
    try:
        return service.get_by_id(empresa_id, comprobante_id)
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


@router.patch(
    "/{empresa_id}/comprobantes/{comprobante_id}",
    response_model=ComprobanteResponse,
)
def actualizar_comprobante(
    empresa_id: int,
    comprobante_id: int,
    cambios: ComprobanteUpdate,
    db: Session = Depends(get_db),
):
    service = ComprobanteService(db)
    try:
        return service.update(
            empresa_id=empresa_id,
            comprobante_id=comprobante_id,
            cambios=cambios.model_dump(exclude_unset=True),
        )
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except ConflictError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except ValidationError as error:
        raise HTTPException(
            status_code=422,
            detail=error.errors(include_context=False),
        ) from error


@router.delete(
    "/{empresa_id}/comprobantes/{comprobante_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def eliminar_comprobante(
    empresa_id: int,
    comprobante_id: int,
    db: Session = Depends(get_db),
):
    service = ComprobanteService(db)
    try:
        service.delete(empresa_id, comprobante_id)
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except ConflictError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    return Response(status_code=status.HTTP_204_NO_CONTENT)
