from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from sqlalchemy.orm import Session

from backend.app.core.database import get_db
from backend.app.schemas.cuenta_contable import AsignarCuenta, CuentaDatos, CuentasLote, VaciarPlan
from backend.app.services.cuenta_contable_service import CuentaContableService, CuentaConflictError

router = APIRouter()
Libro = Literal["rvie", "rce"]
Periodo = Annotated[str, Path(pattern=r"^[0-9]{4}(0[1-9]|1[0-2])$")]


def _run(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except CuentaConflictError as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/{empresa_id}/plan-contable")
def listar(empresa_id: int, db: Session = Depends(get_db)):
    return _run(CuentaContableService(db).listar, empresa_id)


@router.post("/{empresa_id}/plan-contable")
def agregar(empresa_id: int, datos: CuentasLote, db: Session = Depends(get_db)):
    return _run(CuentaContableService(db).guardar, empresa_id, datos.cuentas)


@router.get("/{empresa_id}/plan-contable/depuracion")
def previsualizar_depuracion(empresa_id: int, db: Session = Depends(get_db)):
    return _run(CuentaContableService(db).previsualizar_depuracion, empresa_id)


@router.post("/{empresa_id}/plan-contable/depuracion")
def depurar(empresa_id: int, datos: CuentasLote, db: Session = Depends(get_db)):
    return _run(CuentaContableService(db).depurar, empresa_id, datos.cuentas)


@router.get("/{empresa_id}/plan-contable/comprobantes-asignados")
def comprobantes_asignados(
    empresa_id: int, codigo: Annotated[str | None, Query(pattern=r"^[0-9]{2,12}$")] = None,
    origen: Literal["CLASIFICACION", "DIARIO", "CARTERA"] | None = None,
    pagina: Annotated[int, Query(ge=1, le=1000000)] = 1,
    por_pagina: Annotated[int, Query(ge=1, le=150)] = 100,
    db: Session = Depends(get_db),
):
    return _run(CuentaContableService(db).comprobantes_asignados, empresa_id, codigo, origen, pagina, por_pagina)


@router.post("/{empresa_id}/plan-contable/vaciar")
def vaciar(empresa_id: int, datos: VaciarPlan, db: Session = Depends(get_db)):
    return _run(CuentaContableService(db).vaciar, empresa_id, datos.cuentas)


@router.put("/{empresa_id}/plan-contable/{codigo}")
def editar(empresa_id: int, codigo: str, datos: CuentaDatos, db: Session = Depends(get_db)):
    if datos.codigo != codigo:
        raise HTTPException(400, "El código de una cuenta no se puede cambiar.")
    return _run(CuentaContableService(db).guardar, empresa_id, [datos], editar=True)


@router.post("/{empresa_id}/plan-contable/{codigo}/eliminar")
def eliminar(empresa_id: int, codigo: str, datos: CuentaDatos, db: Session = Depends(get_db)):
    if datos.codigo != codigo:
        raise HTTPException(400, "El código no corresponde a la cuenta seleccionada.")
    return _run(CuentaContableService(db).eliminar, empresa_id, datos)


@router.get("/{empresa_id}/clasificacion-contable/{libro}/{periodo}")
def clasificaciones(empresa_id: int, libro: Libro, periodo: Periodo, db: Session = Depends(get_db)):
    return _run(CuentaContableService(db).clasificaciones, empresa_id, libro, periodo)


@router.put("/{empresa_id}/clasificacion-contable/{libro}/{periodo}")
def asignar(empresa_id: int, libro: Libro, periodo: Periodo, datos: AsignarCuenta, db: Session = Depends(get_db)):
    return _run(CuentaContableService(db).asignar, empresa_id, libro, periodo, datos)


@router.get("/{empresa_id}/comprobantes-contables/{libro}/{periodo}")
def locales(empresa_id: int, libro: Libro, periodo: Periodo, db: Session = Depends(get_db)):
    return _run(CuentaContableService(db).comprobantes_locales, empresa_id, libro, periodo)
