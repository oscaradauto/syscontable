"""Operaciones exclusivamente locales sobre una descarga SIRE."""
import json
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.orm import Session

from backend.app.core.database import get_db
from backend.app.core.sire_texto import MAX_PAQUETE
from backend.app.services.sire_importacion_service import SireImportacionService, SireImportConflict

router = APIRouter()


def _run(fn, *args):
    try:
        return fn(*args)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except SireImportConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/{empresa_id}/sire-importacion/{libro}/{periodo}/previsualizar")
def previsualizar(empresa_id: int, libro: Literal["rvie", "rce"], periodo: str,
                  archivo: UploadFile = File(...), origen: str = Form(...), ticket: str = Form(""),
                  soles: bool = Form(...), db: Session = Depends(get_db)):
    try:
        contenido = archivo.file.read(MAX_PAQUETE + 1)
    finally:
        archivo.file.close()
    return _run(SireImportacionService(db).previsualizar, empresa_id, libro, periodo, origen, ticket, contenido, soles)


@router.post("/{empresa_id}/sire-importacion/{libro}/{periodo}/confirmar")
def confirmar(empresa_id: int, libro: Literal["rvie", "rce"], periodo: str,
              archivo: UploadFile = File(...), origen: str = Form(...), ticket: str = Form(""),
              soles: bool = Form(...), huella: str = Form(...), seleccion: str = Form(...),
              db: Session = Depends(get_db)):
    try:
        contenido = archivo.file.read(MAX_PAQUETE + 1)
    finally:
        archivo.file.close()
    try:
        if len(seleccion) > 150_000:
            raise ValueError
        filas = json.loads(seleccion)
    except ValueError as exc:
        raise HTTPException(400, "Selección de filas no válida.") from exc
    return _run(SireImportacionService(db).confirmar, empresa_id, libro, periodo, origen,
                ticket, contenido, soles, huella, filas)
