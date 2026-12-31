from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.app.core.database import get_db
from backend.app.core.secret_encryption import SecretEncryptionError, validate_encryption_key
from backend.app.schemas.sunat_connection import (
    SunatCpeValidationInput,
    SunatCpeConfigInput,
    SunatCpeConfigResponse,
    SunatConnectionTestInput,
    SunatConnectionTestResponse,
)
from backend.app.services.empresa_sunat_service import EmpresaSunatService
from backend.app.services.sunat_api_service import SunatApiError, SunatApiService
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
        config_service = EmpresaSunatService(db)
        config = config_service.obtener(empresa_id)

        # El Client ID se obtiene de la configuración de la empresa.
        # Las tres credenciales se ingresan explícitamente en cada conexión.
        oauth_service = SunatOAuthService(db)
        usuario_sol = datos.usuario_sol.get_secret_value()
        clave_sol = datos.clave_sol.get_secret_value()
        client_secret = datos.client_secret.get_secret_value()
        # Evita autenticar si después no podremos cifrar las credenciales para SIRE.
        validate_encryption_key()
        token = oauth_service.probar_credenciales(
            empresa_id=empresa_id,
            servicio=datos.servicio,
            usuario_sol=usuario_sol,
            clave_sol=clave_sol,
            client_secret=client_secret,
        )

        # Guardar las credenciales cifradas únicamente después de autenticar.
        config_service.guardar(
            empresa_id=empresa_id,
            client_id=config.client_id,
            usuario_sol=usuario_sol,
            clave_sol=clave_sol,
            client_secret=client_secret,
            ambiente=config.ambiente,
        )

        oauth_service.invalidar_tokens_empresa(empresa_id)

        return SunatConnectionTestResponse(
            estado="conectado",
            servicio=datos.servicio,
            ambiente=config.ambiente,
            tipo_token=token.token_type,
            vigencia_segundos=token.expires_in,
            mensaje=(
                "SUNAT autenticó correctamente usando las credenciales "
                "guardadas de forma cifrada. El token no se devuelve al cliente."
            ),
        )
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except (ValueError, SecretEncryptionError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except SunatOAuthError as error:
        raise HTTPException(status_code=error.status_code, detail=str(error)) from error


@router.get(
    "/{empresa_id}/sunat/sire/periodos",
    summary="Consultar periodos habilitados de RVIE o RCE en SUNAT",
)
def consultar_periodos_sire(
    empresa_id: int,
    libro: Literal["rvie", "rce"] = "rvie",
    db: Session = Depends(get_db),
):
    try:
        return SunatApiService(db).consultar_periodos_sire(empresa_id, libro)
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except (SunatApiError, SunatOAuthError) as error:
        raise HTTPException(status_code=error.status_code, detail=str(error)) from error


def _error_configuracion_cpe():
    return HTTPException(status_code=503, detail=(
        "No se pudo acceder a la configuración CPE. Verifica MySQL y las migraciones de Alembic."
    ))


@router.get(
    "/{empresa_id}/sunat/consulta-cpe/configuracion",
    response_model=SunatCpeConfigResponse,
    summary="Consultar configuración CPE sin devolver secretos",
)
def obtener_configuracion_cpe(empresa_id: int, db: Session = Depends(get_db)):
    try:
        config = SunatOAuthService(db).obtener_configuracion_cpe(empresa_id)
        return SunatCpeConfigResponse(
            configurada=config is not None, client_id=config.client_id if config else None
        )
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except SQLAlchemyError:
        raise _error_configuracion_cpe() from None


@router.put(
    "/{empresa_id}/sunat/consulta-cpe/configuracion",
    response_model=SunatCpeConfigResponse,
    summary="Validar y guardar credenciales independientes de CPE",
)
def configurar_cpe(
    empresa_id: int, datos: SunatCpeConfigInput, db: Session = Depends(get_db),
):
    try:
        config = SunatOAuthService(db).configurar_cpe(
            empresa_id, datos.client_id, datos.client_secret.get_secret_value()
        )
        return SunatCpeConfigResponse(configurada=True, client_id=config.client_id)
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except (ValueError, SecretEncryptionError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except SunatOAuthError as error:
        raise HTTPException(status_code=error.status_code, detail=str(error)) from error
    except SQLAlchemyError:
        raise _error_configuracion_cpe() from None


@router.post(
    "/{empresa_id}/sunat/consulta-cpe",
    summary="Consultar la validez de un comprobante electrónico en SUNAT",
)
def consultar_validez_cpe(
    empresa_id: int,
    datos: SunatCpeValidationInput,
    db: Session = Depends(get_db),
):
    try:
        return SunatApiService(db).validar_comprobante(
            empresa_id,
            datos.model_dump(by_alias=True, exclude_none=True),
        )
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except (ValueError, SecretEncryptionError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except (SunatApiError, SunatOAuthError) as error:
        raise HTTPException(status_code=error.status_code, detail=str(error)) from error
    except SQLAlchemyError:
        raise _error_configuracion_cpe() from None
