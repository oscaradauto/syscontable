from fastapi import APIRouter, Request

router = APIRouter()


@router.get("/health")
def health_check(request: Request):
    result = {
        "status": "ok",
        "application": "Syscontable",
        "message": "API funcionando correctamente"
    }
    version = getattr(request.app.state, "packaged_version", None)
    if version is not None:
        result["packaged_version"] = version
    return result
