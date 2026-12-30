"""API de lectura y conciliación de propuestas; no presenta ni cambia libros."""
from typing import Literal

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy.orm import Session

from backend.app.core.database import get_db
from backend.app.services.sire_conciliacion_service import MAX_ARCHIVO, SireConciliacionService
from backend.app.services.sunat_api_service import SunatApiError
from backend.app.services.sunat_oauth_service import SunatOAuthError

router = APIRouter()
Libro = Literal["rvie", "rce"]


def _ejecutar(funcion, *args):
    try:
        return funcion(*args)
    except LookupError as error:
        raise HTTPException(404, str(error)) from error
    except (ValueError, UnicodeError) as error:
        raise HTTPException(400, str(error)) from error
    except (SunatApiError, SunatOAuthError) as error:
        raise HTTPException(error.status_code, str(error)) from error


@router.post("/{empresa_id}/sunat/sire/{libro}/{periodo}/propuesta/tickets")
def solicitar_ticket(empresa_id: int, libro: Libro, periodo: str, db: Session = Depends(get_db)):
    return _ejecutar(SireConciliacionService(db).solicitar, empresa_id, libro, periodo)


@router.get("/{empresa_id}/sunat/sire/{libro}/{periodo}/propuesta/tickets/{ticket}")
def consultar_ticket(empresa_id: int, libro: Libro, periodo: str, ticket: str,
                     db: Session = Depends(get_db)):
    return _ejecutar(SireConciliacionService(db).consultar, empresa_id, libro, periodo, ticket, True)


@router.post("/{empresa_id}/sunat/sire/{libro}/{periodo}/propuesta/comparar-archivo")
def comparar_archivo(empresa_id: int, libro: Libro, periodo: str,
                     archivo: UploadFile = File(...), db: Session = Depends(get_db)):
    if not (archivo.filename or "").lower().endswith((".zip", ".txt")):
        raise HTTPException(400, "Selecciona un TXT o ZIP original de la propuesta SUNAT.")
    try:
        contenido = archivo.file.read(MAX_ARCHIVO + 1)
        if len(contenido) > MAX_ARCHIVO:
            raise HTTPException(413, "El archivo supera 20 MB.")
        return _ejecutar(SireConciliacionService(db).comparar_archivo,
                         empresa_id, libro, periodo, contenido)
    finally:
        archivo.file.close()


@router.post("/{empresa_id}/sunat/sire/rvie/{periodo}/registro/tickets")
def solicitar_registro(empresa_id: int, periodo: str, db: Session = Depends(get_db)):
    return _ejecutar(SireConciliacionService(db).solicitar_registro_rvie, empresa_id, periodo)


@router.get("/{empresa_id}/sunat/sire/rvie/{periodo}/registro/tickets/{ticket}")
def consultar_registro(empresa_id: int, periodo: str, ticket: str, db: Session = Depends(get_db)):
    return _ejecutar(SireConciliacionService(db).consultar_registro_rvie, empresa_id, periodo, ticket)


@router.post("/{empresa_id}/sunat/sire/rce/{periodo}/registro/tickets")
def solicitar_registro_rce(empresa_id: int, periodo: str, moneda: Literal["PEN", "USD"] = "PEN",
                           db: Session = Depends(get_db)):
    return _ejecutar(SireConciliacionService(db).solicitar_registro_rce, empresa_id, periodo, moneda)


@router.get("/{empresa_id}/sunat/sire/rce/{periodo}/registro/tickets/{ticket}")
def consultar_registro_rce(empresa_id: int, periodo: str, ticket: str, db: Session = Depends(get_db)):
    return _ejecutar(SireConciliacionService(db).consultar_registro_rce, empresa_id, periodo, ticket)
