from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from backend.app.core.config import settings
from backend.app.api.routes.health import router as health_router
from backend.app.api.routes.empresas import router as empresas_router
from backend.app.api.routes.empresa_sunat import router as empresa_sunat_router
from backend.app.api.routes.sunat_connection import (
    router as sunat_connection_router,
)


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    debug=settings.APP_DEBUG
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


@app.get("/")
def root():
    return {
        "application": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "status": "running"
    }
