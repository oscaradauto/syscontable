"""Punto de entrada para empaquetar la API local de Syscontable."""

import uvicorn

from backend.app.main import app
from backend.app.core.config import settings


if __name__ == "__main__":
    uvicorn.run(
        app,
        host=settings.API_HOST,
        port=settings.API_PORT,
        log_level="info",
    )
