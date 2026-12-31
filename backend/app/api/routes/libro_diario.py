"""API de Libro Diario exclusivamente local."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.app.core.database import get_db
from backend.app.schemas.libro_diario import DiarioConfirmar, DiarioPreparar
from backend.app.services.libro_diario_service import LibroDiarioService, DiarioConflictError

router = APIRouter()


def _run(fn, *args):
    try:
        return fn(*args)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except DiarioConflictError as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/{empresa_id}/libro-diario/{periodo}")
def listar(empresa_id: int, periodo: str, db: Session = Depends(get_db)):
    return _run(LibroDiarioService(db).listar, empresa_id, periodo)


@router.post("/{empresa_id}/libro-diario/{periodo}/previsualizar")
def preparar(empresa_id: int, periodo: str, datos: DiarioPreparar, db: Session = Depends(get_db)):
    return _run(LibroDiarioService(db).preparar, empresa_id, periodo, datos)


@router.post("/{empresa_id}/libro-diario/{periodo}/confirmar")
def confirmar(empresa_id: int, periodo: str, datos: DiarioConfirmar, db: Session = Depends(get_db)):
    return _run(LibroDiarioService(db).confirmar, empresa_id, periodo, datos)
