from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from backend.app.core.database import get_db
from backend.app.schemas.sunat_connection import (
    SunatConnectionTestInput,
    SunatConnectionTestResponse,
)
from backend.app.services.empresa_sunat_service import EmpresaSunatService
from backend.app.services.sunat_oauth_service import (
    SunatOAuthError,
    SunatOAuthService,
)


router = APIRouter()


@router.post(
    "/{empresa_id}/sunat/probar-conexion",
    response_model=SunatConnectionTestResponse,
    summary="Probar autenticación de una empresa con SUNAT",
)
def probar_conexion_sunat(
    empresa_id: int,
    datos: SunatConnectionTestInput,
    db: Session = Depends(get_db),
):
    try:
        config = EmpresaSunatService(db).obtener(empresa_id)
        token = SunatOAuthService(db).obtener_token(
            empresa_id=empresa_id,
            servicio=datos.servicio,
            force_refresh=True,
        )
        return SunatConnectionTestResponse(
            estado="conectado",
            servicio=datos.servicio,
            ambiente=config.ambiente,
            tipo_token=token.token_type,
            vigencia_segundos=token.expires_in,
            mensaje=(
                "SUNAT autenticó las credenciales y emitió un token. "
                "El token no se devuelve al cliente."
            ),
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
    except SunatOAuthError as error:
        raise HTTPException(
            status_code=error.status_code,
            detail=str(error),
        ) from error
