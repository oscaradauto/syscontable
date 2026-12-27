
from fastapi import FastAPI

from backend.app.core.config import settings
from backend.app.api.routes.health import router as health_router
from backend.app.api.routes.empresas import router as empresas_router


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


@app.get("/")
def root():
    return {
        "application": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "status": "running"
    }
