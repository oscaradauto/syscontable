"""Informes locales de Mayor, balance y cuentas comerciales."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.app.core.database import get_db
from backend.app.services.informes_contables_service import InformesContablesService

router = APIRouter()


@router.get("/{empresa_id}/informes-contables")
def consultar(empresa_id: int, desde: str, hasta: str, db: Session = Depends(get_db)):
    try:
        return InformesContablesService(db).consultar(empresa_id, desde, hasta)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
