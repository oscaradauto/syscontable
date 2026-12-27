import requests


class SunatApiError(RuntimeError):
    """Error controlado al consumir la API de Syscontable."""


class SunatApiClient:
    def __init__(
        self,
        base_url: str = "http://127.0.0.1:8000",
        timeout: int = 20,
    ):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.session = requests.Session()

    def _request(self, method: str, path: str, **kwargs):
        try:
            response = self.session.request(
                method,
                f"{self.base_url}{path}",
                timeout=self.timeout,
                **kwargs,
            )
        except requests.RequestException as error:
            raise SunatApiError(
                "No fue posible comunicarse con Syscontable. "
                "Verifica que el backend esté iniciado."
            ) from error

        try:
            data = response.json() if response.content else {}
        except ValueError:
            data = {}

        if not response.ok:
            detail = data.get("detail")
            if isinstance(detail, list):
                detail = "; ".join(
                    item.get("msg", "Dato inválido")
                    for item in detail
                )
            raise SunatApiError(
                str(detail or f"Error HTTP {response.status_code}")
            )
        return data

    def listar_empresas(self) -> list[dict]:
        return self._request(
            "GET",
            "/api/v1/empresas/",
            params={"activo": "true", "limit": 500},
        )

    def guardar_configuracion(
        self,
        empresa_id: int,
        datos: dict,
    ) -> dict:
        return self._request(
            "PUT",
            f"/api/v1/empresas/{empresa_id}/sunat",
            json=datos,
        )

    def probar_conexion(self, empresa_id: int, servicio: str) -> dict:
        return self._request(
            "POST",
            f"/api/v1/empresas/{empresa_id}/sunat/probar-conexion",
            json={"servicio": servicio},
        )
