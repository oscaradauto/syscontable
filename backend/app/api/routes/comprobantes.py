import json
from datetime import date

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile, status
from pydantic import ValidationError
from sqlalchemy.orm import Session

from backend.app.core.database import get_db
from backend.app.schemas.comprobante import (
    ComprobanteCreate,
    ComprobanteResponse,
    ComprobanteUpdate,
)
from backend.app.services.comprobante_import_service import (
    ComprobanteImportService,
    ImportConflictError,
    ImportFileError,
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


@router.post(
    "/{empresa_id}/comprobantes/importacion/previsualizar",
    response_model=dict,
)
async def previsualizar_importacion_comprobantes(
    empresa_id: int,
    archivo: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    contenido = await archivo.read(10 * 1024 * 1024 + 1)
    await archivo.close()
    service = ComprobanteImportService(db)
    try:
        return service.previsualizar(empresa_id, contenido, archivo.filename or "")
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except (ImportFileError, ValueError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.post(
    "/{empresa_id}/comprobantes/importacion/confirmar",
    response_model=dict,
)
async def confirmar_importacion_comprobantes(
    empresa_id: int,
    archivo: UploadFile = File(...),
    filas_autorizadas: str | None = Form(default=None),
    db: Session = Depends(get_db),
):
    contenido = await archivo.read(10 * 1024 * 1024 + 1)
    await archivo.close()
    service = ComprobanteImportService(db)
    try:
        seleccion = None
        if filas_autorizadas is not None:
            try:
                seleccion = json.loads(filas_autorizadas)
            except json.JSONDecodeError as error:
                raise ImportFileError("La selección de filas no es válida.") from error
            if not isinstance(seleccion, list):
                raise ImportFileError("La selección de filas debe ser una lista.")
        return service.confirmar(
            empresa_id, contenido, archivo.filename or "", seleccion
        )
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except ImportConflictError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except ImportFileError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
