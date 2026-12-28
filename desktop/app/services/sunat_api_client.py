import os

import requests


class SunatApiError(RuntimeError):
    """Error controlado al consumir la API de Syscontable."""


class SunatApiClient:
    def __init__(
        self,
        base_url: str | None = None,
        timeout: int = 20,
    ):
        configured_url = base_url or os.getenv(
            "SYSCONTABLE_API_URL",
            "http://127.0.0.1:8000",
        )
        self.base_url = configured_url.rstrip("/")
        self.timeout = timeout
        self.session = requests.Session()

    def _request(
        self,
        method: str,
        path: str,
        *,
        allow_not_found: bool = False,
        **kwargs,
    ):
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
                f"Verifica que el backend esté iniciado en {self.base_url}."
            ) from error

        if response.status_code == 404 and allow_not_found:
            return None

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

    def obtener_configuracion(
        self,
        empresa_id: int,
    ) -> dict | None:
        """Devuelve la configuración pública, nunca las credenciales."""
        return self._request(
            "GET",
            f"/api/v1/empresas/{empresa_id}/sunat",
            allow_not_found=True,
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

    def probar_conexion(
        self,
        empresa_id: int,
        servicio: str,
        credenciales: dict | None = None,
    ) -> dict:
        """Autentica usando secretos guardados; permite reemplazarlos opcionalmente."""
        return self._request(
            "POST",
            f"/api/v1/empresas/{empresa_id}/sunat/probar-conexion",
            json={"servicio": servicio, **(credenciales or {})},
        )

    def consultar_periodos_sire(
        self,
        empresa_id: int,
        libro: str = "rvie",
    ) -> dict | list:
        return self._request(
            "GET",
            f"/api/v1/empresas/{empresa_id}/sunat/sire/periodos",
            params={"libro": libro},
        )

    def consultar_validez_cpe(self, empresa_id: int, datos: dict) -> dict:
        return self._request(
            "POST",
            f"/api/v1/empresas/{empresa_id}/sunat/consulta-cpe",
            json=datos,
        )


    def listar_todas_empresas(self) -> list[dict]:
        """Lista empresas activas e inactivas para administración."""
        return self._request(
            "GET",
            "/api/v1/empresas/",
            params={"skip": 0, "limit": 500},
        )

    def crear_empresa(self, datos: dict) -> dict:
        return self._request(
            "POST",
            "/api/v1/empresas/",
            json=datos,
        )

    def actualizar_empresa(self, empresa_id: int, datos: dict) -> dict:
        return self._request(
            "PUT",
            f"/api/v1/empresas/{empresa_id}",
            json=datos,
        )

    def desactivar_empresa(self, empresa_id: int) -> dict:
        return self._request(
            "PATCH",
            f"/api/v1/empresas/{empresa_id}/desactivar",
        )

    def activar_empresa(self, empresa_id: int) -> dict:
        return self._request(
            "PATCH",
            f"/api/v1/empresas/{empresa_id}/activar",
        )
