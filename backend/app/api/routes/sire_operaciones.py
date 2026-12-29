"""Preparación, confirmación y seguimiento SIRE; sin presentación de libros."""
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from backend.app.core.database import get_db
from backend.app.services.sire_operacion_service import SireOperacionService
from backend.app.services.comprobante_service import ConflictError
from backend.app.services.sunat_api_service import SunatApiError
from backend.app.services.sunat_oauth_service import SunatOAuthError

router = APIRouter()
Libro = Literal["rvie", "rce"]
RUTA = "/{empresa_id}/sunat/sire/{libro}/{periodo}/operaciones"


class Preparacion(BaseModel):
    accion: Literal["ACEPTAR", "COMPLEMENTAR", "REEMPLAZAR"]


class Confirmacion(BaseModel):
    confirmacion: str = Field(max_length=80)
    huella: str = Field(pattern=r"^[a-f0-9]{64}$")


def invocar(func, *args):
    try:
        return func(*args)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ConflictError as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except (SunatApiError, SunatOAuthError) as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


@router.post(RUTA)
def preparar(empresa_id: int, libro: Libro, periodo: str, datos: Preparacion, db: Session = Depends(get_db)):
    return invocar(SireOperacionService(db).preparar, empresa_id, libro, periodo, datos.accion)


@router.get(RUTA)
def listar(empresa_id: int, libro: Libro, periodo: str, db: Session = Depends(get_db)):
    return invocar(SireOperacionService(db).listar, empresa_id, libro, periodo)


@router.post(RUTA + "/{operacion_id}/revisar")
def revisar(empresa_id: int, libro: Libro, periodo: str, operacion_id: str, db: Session = Depends(get_db)):
    return invocar(SireOperacionService(db).revisar, empresa_id, libro, periodo, operacion_id)


@router.post(RUTA + "/{operacion_id}/ejecutar")
def ejecutar(request: Request, empresa_id: int, libro: Libro, periodo: str, operacion_id: str,
             datos: Confirmacion, db: Session = Depends(get_db)):
    if request.client is None or request.client.host not in ("127.0.0.1", "::1"):
        raise HTTPException(403, "El envío solo está permitido desde el equipo local.")
    return invocar(SireOperacionService(db).ejecutar, empresa_id, libro, periodo, operacion_id,
                   datos.confirmacion, datos.huella)


@router.post(RUTA + "/{operacion_id}/seguimiento")
def seguimiento(empresa_id: int, libro: Libro, periodo: str, operacion_id: str, db: Session = Depends(get_db)):
    return invocar(SireOperacionService(db).seguimiento, empresa_id, libro, periodo, operacion_id)


@router.get(RUTA + "/{operacion_id}/eventos")
def eventos(empresa_id: int, libro: Libro, periodo: str, operacion_id: str, db: Session = Depends(get_db)):
    return invocar(SireOperacionService(db).eventos, empresa_id, libro, periodo, operacion_id)
