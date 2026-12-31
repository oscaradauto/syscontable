from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from backend.app.core.config import settings
from backend.app.core.local_auth import KEY_HEADER, get_local_api_key, local_host_header, valid_local_key
from ipaddress import ip_address
from backend.app.api.routes.health import router as health_router
from backend.app.api.routes.empresas import router as empresas_router
from backend.app.api.routes.empresa_sunat import router as empresa_sunat_router
from backend.app.api.routes.comprobantes import router as comprobantes_router
from backend.app.api.routes.libro_diario import router as libro_diario_router
from backend.app.api.routes.cartera import router as cartera_router
from backend.app.api.routes.informes_contables import router as informes_contables_router
from backend.app.api.routes.cuentas_contables import router as cuentas_contables_router
from backend.app.api.routes.sire_importacion import router as sire_importacion_router
from backend.app.api.routes.sire_propuestas import router as sire_propuestas_router
from backend.app.api.routes.sire_operaciones import router as sire_operaciones_router
from backend.app.api.routes.sunat_connection import (
    router as sunat_connection_router,
)


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    debug=False
)


# Las rutas de diagnóstico no contienen información contable. Toda otra ruta
# requiere la credencial privada del escritorio antes de procesar su contenido.
_PUBLIC_LOCAL_PATHS = {"/", "/api/v1/health", "/docs", "/redoc",
                       "/openapi.json", "/docs/oauth2-redirect"}


@app.middleware("http")
async def proteger_api_local(request: Request, call_next):
    try:
        peer_is_local = request.client is not None and ip_address(request.client.host).is_loopback
        # Host también se comprueba: una página externa no debe usar DNS
        # rebinding para acceder al proceso de escritorio.
        peer_is_local = peer_is_local and local_host_header(request.headers.get("host", ""))
    except (ValueError, TypeError):
        peer_is_local = False
    if not peer_is_local:
        return JSONResponse(status_code=403, content={"detail": "La API solo admite conexiones locales."})
    if request.url.path not in _PUBLIC_LOCAL_PATHS or request.method not in ("GET", "HEAD"):
        provided = request.headers.get(KEY_HEADER, "")
        try:
            autorizado = bool(provided) and valid_local_key(provided, get_local_api_key())
        except (OSError, ValueError):
            return JSONResponse(status_code=503, content={"detail": "No se pudo acceder a la seguridad local de Syscontable."})
        if not autorizado:
            return JSONResponse(status_code=401, content={"detail": "Solicitud local no autorizada. Inicia Syscontable desde el escritorio."})
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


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


app.include_router(libro_diario_router, prefix="/api/v1/empresas", tags=["Libro Diario local"])
app.include_router(cartera_router, prefix="/api/v1/empresas", tags=["Cartera local"])
app.include_router(informes_contables_router, prefix="/api/v1/empresas", tags=["Informes contables locales"])
app.include_router(cuentas_contables_router, prefix="/api/v1/empresas", tags=["Plan contable"])
app.include_router(sire_importacion_router, prefix="/api/v1/empresas", tags=["Importación SIRE local"])
app.include_router(sire_propuestas_router, prefix="/api/v1/empresas", tags=["SIRE propuestas"])
app.include_router(sire_operaciones_router, prefix="/api/v1/empresas", tags=["SIRE operaciones"])


@app.get("/")
def root():
    return {
        "application": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "status": "running"
    }
