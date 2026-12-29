from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from backend.app.core.config import settings
from backend.app.api.routes.health import router as health_router
from backend.app.api.routes.empresas import router as empresas_router
from backend.app.api.routes.empresa_sunat import router as empresa_sunat_router
from backend.app.api.routes.comprobantes import router as comprobantes_router
from backend.app.api.routes.sire_propuestas import router as sire_propuestas_router
from backend.app.api.routes.sire_operaciones import router as sire_operaciones_router
from backend.app.api.routes.sunat_connection import (
    router as sunat_connection_router,
)


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    debug=settings.APP_DEBUG
)


def _mensaje_validacion_espanol(error: dict) -> str:
    """Convierte los errores de validación de FastAPI/Pydantic a español."""
    ubicacion = error.get("loc", ())
    campo = str(ubicacion[-1]).lower() if ubicacion else ""
    tipo = error.get("type", "")
    mensaje = str(error.get("msg", ""))

    if campo == "email" or "email" in mensaje.lower():
        return "Ingresa una dirección de correo electrónico válida."
    if tipo == "missing":
        nombres = {
            "ruc": "El RUC",
            "razon_social": "La razón social",
            "client_id": "El Client ID",
            "client_secret": "El Client Secret",
        }
        return f"{nombres.get(campo, 'Este dato')} es obligatorio."
    if tipo in ("string_too_short", "string_too_long"):
        return "El dato ingresado no cumple con la longitud permitida."
    if tipo in ("int_parsing", "int_type"):
        return "Ingresa un número entero válido."
    if tipo in ("float_parsing", "float_type"):
        return "Ingresa un número válido."
    if tipo == "bool_parsing":
        return "Ingresa un valor válido."
    if mensaje.lower().startswith("value error,"):
        return mensaje.split(",", 1)[1].strip()
    if mensaje.lower().startswith("value error:"):
        return mensaje.split(":", 1)[1].strip()
    return "Revisa los datos ingresados e intenta nuevamente."


@app.exception_handler(RequestValidationError)
async def manejar_error_validacion(
    request: Request,
    exc: RequestValidationError,
):
    errores = [
        {"msg": _mensaje_validacion_espanol(error)}
        for error in exc.errors()
    ]
    return JSONResponse(
        status_code=422,
        content={"detail": errores},
    )


app.include_router(
    health_router,
    prefix="/api/v1",
    tags=["Health"]
)

app.include_router(
    empresas_router,
    prefix="/api/v1/empresas",
    tags=["Empresas"]
)

app.include_router(
    empresa_sunat_router,
    prefix="/api/v1/empresas",
    tags=["Configuración SUNAT"]
)

app.include_router(
    sunat_connection_router,
    prefix="/api/v1/empresas",
    tags=["Conexión SUNAT"]
)

app.include_router(
    comprobantes_router,
    prefix="/api/v1/empresas",
    tags=["Comprobantes"]
)


app.include_router(sire_propuestas_router, prefix="/api/v1/empresas", tags=["SIRE propuestas"])
app.include_router(sire_operaciones_router, prefix="/api/v1/empresas", tags=["SIRE operaciones"])


@app.get("/")
def root():
    return {
        "application": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "status": "running"
    }
