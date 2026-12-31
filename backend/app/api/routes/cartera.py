from datetime import date
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from backend.app.core.database import get_db
from backend.app.schemas.cartera import RegistrarCartera, RevertirCartera
from backend.app.services.cartera_service import CarteraService, CarteraConflictError

router = APIRouter()


def _run(fn, *args):
    try:
        return fn(*args)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except CarteraConflictError as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/{empresa_id}/cartera")
def listar(empresa_id: int, operacion: Literal["VENTA","COMPRA"], al: date, db: Session=Depends(get_db)):
    return _run(CarteraService(db).listar,empresa_id,operacion,al)


@router.get("/{empresa_id}/cartera/{asiento_id}")
def detalle(empresa_id: int, asiento_id: int, al: date, db: Session=Depends(get_db)):
    return _run(CarteraService(db).detalle,empresa_id,asiento_id,al)


@router.post("/{empresa_id}/cartera/{asiento_id}/movimientos")
def registrar(empresa_id: int, asiento_id: int, datos: RegistrarCartera, db: Session=Depends(get_db)):
    return _run(CarteraService(db).registrar,empresa_id,asiento_id,datos)


@router.post("/{empresa_id}/cartera/{asiento_id}/movimientos/{movimiento_id}/reversar")
def reversar(empresa_id: int, asiento_id: int, movimiento_id: int, datos: RevertirCartera, db: Session=Depends(get_db)):
    return _run(CarteraService(db).registrar,empresa_id,asiento_id,datos,movimiento_id)
