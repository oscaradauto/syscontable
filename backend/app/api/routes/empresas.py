
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from backend.app.core.database import get_db
from backend.app.schemas.empresa import (
    EmpresaCreate,
    EmpresaUpdate,
    EmpresaResponse
)
from backend.app.services.empresa_service import EmpresaService


router = APIRouter()


@router.post(
    "/",
    response_model=EmpresaResponse,
    status_code=status.HTTP_201_CREATED
)
def crear_empresa(
    datos: EmpresaCreate,
    db: Session = Depends(get_db)
):
    service = EmpresaService(db)

    try:
        return service.create(**datos.model_dump())

    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(error)
        )


@router.get(
    "/",
    response_model=list[EmpresaResponse]
)
def listar_empresas(
    skip: int = 0,
    limit: int = 100,
    activo: bool | None = None,
    db: Session = Depends(get_db)
):
    service = EmpresaService(db)

    try:
        return service.get_all(
            skip=skip,
            limit=limit,
            activo=activo
        )

    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(error)
        )


@router.get(
    "/{empresa_id}",
    response_model=EmpresaResponse
)
def obtener_empresa(
    empresa_id: int,
    db: Session = Depends(get_db)
):
    service = EmpresaService(db)

    try:
        return service.get_by_id(empresa_id)

    except LookupError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error)
        )


@router.put(
    "/{empresa_id}",
    response_model=EmpresaResponse
)
def actualizar_empresa(
    empresa_id: int,
    datos: EmpresaUpdate,
    db: Session = Depends(get_db)
):
    service = EmpresaService(db)

    try:
        return service.update(
            empresa_id=empresa_id,
            **datos.model_dump()
        )

    except LookupError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error)
        )

    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(error)
        )


@router.patch(
    "/{empresa_id}/desactivar",
    response_model=EmpresaResponse
)
def desactivar_empresa(
    empresa_id: int,
    db: Session = Depends(get_db)
):
    service = EmpresaService(db)

    try:
        return service.deactivate(empresa_id)

    except LookupError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error)
        )


@router.patch(
    "/{empresa_id}/activar",
    response_model=EmpresaResponse
)
def activar_empresa(
    empresa_id: int,
    db: Session = Depends(get_db)
):
    service = EmpresaService(db)

    try:
        return service.activate(empresa_id)

    except LookupError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error)
        )
