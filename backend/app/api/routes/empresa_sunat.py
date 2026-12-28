from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from backend.app.core.database import get_db
from backend.app.schemas.empresa_sunat import (
    EmpresaSunatConfigInput,
    EmpresaSunatConfigResponse,
)
from backend.app.services.empresa_sunat_service import EmpresaSunatService


router = APIRouter()


@router.get(
    "/{empresa_id}/sunat",
    response_model=EmpresaSunatConfigResponse,
)
def obtener_configuracion_sunat(
    empresa_id: int,
    db: Session = Depends(get_db),
):
    service = EmpresaSunatService(db)
    try:
        return service.obtener(empresa_id)
    except LookupError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error),
        ) from error


@router.put(
    "/{empresa_id}/sunat",
    response_model=EmpresaSunatConfigResponse,
)
def guardar_configuracion_sunat(
    empresa_id: int,
    datos: EmpresaSunatConfigInput,
    db: Session = Depends(get_db),
):
    service = EmpresaSunatService(db)
    try:
        return service.guardar(
            empresa_id=empresa_id,
            client_id=datos.client_id,
            usuario_sol=(
                datos.usuario_sol.get_secret_value()
                if datos.usuario_sol else None
            ),
            clave_sol=(
                datos.clave_sol.get_secret_value()
                if datos.clave_sol else None
            ),
            client_secret=(
                datos.client_secret.get_secret_value()
                if datos.client_secret else None
            ),
            ambiente=datos.ambiente,
        )
    except LookupError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error),
        ) from error
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(error),
        ) from error
