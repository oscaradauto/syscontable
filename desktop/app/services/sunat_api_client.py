import json
import os
from pathlib import Path

import requests

from backend.app.core.local_auth import KEY_HEADER, get_local_api_key, local_api_url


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
        self.session.trust_env = False  # No proxy ni credenciales externas en la API local.

    def _request(
        self,
        method: str,
        path: str,
        *,
        allow_not_found: bool = False,
        timeout: int | None = None,
        **kwargs,
    ):
        try:
            base_url = local_api_url(self.base_url)
            key = get_local_api_key()
        except (OSError, ValueError) as error:
            raise SunatApiError("No se pudo establecer una conexión segura con la API local de Syscontable.") from error
        headers = dict(kwargs.pop("headers", {}) or {})
        headers[KEY_HEADER] = key
        try:
            response = self.session.request(
                method,
                f"{base_url}{path}",
                headers=headers,
                allow_redirects=False,
                timeout=self.timeout if timeout is None else timeout,
                **kwargs,
            )
        except requests.RequestException as error:
            raise SunatApiError(
                "No fue posible comunicarse con Syscontable. "
                f"Verifica que el backend esté iniciado en {self.base_url}."
            ) from error

        if 300 <= response.status_code < 400:
            raise SunatApiError("La API local devolvió una redirección no autorizada.")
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

    def listar_cuentas(self, empresa_id):
        return self._request("GET", f"/api/v1/empresas/{empresa_id}/plan-contable")

    def agregar_cuentas(self, empresa_id, cuentas):
        return self._request("POST", f"/api/v1/empresas/{empresa_id}/plan-contable", json={"cuentas": cuentas})

    def previsualizar_depuracion_plan(self, empresa_id):
        return self._request("GET", f"/api/v1/empresas/{empresa_id}/plan-contable/depuracion")

    def depurar_plan_contable(self, empresa_id, cuentas):
        return self._request("POST", f"/api/v1/empresas/{empresa_id}/plan-contable/depuracion", json={"cuentas": cuentas})

    def comprobantes_asignados(self, empresa_id, codigo=None, origen=None, pagina=1):
        params = {"pagina": pagina}
        if codigo:
            params["codigo"] = codigo
        if origen:
            params["origen"] = origen
        return self._request("GET", f"/api/v1/empresas/{empresa_id}/plan-contable/comprobantes-asignados", params=params)

    def vaciar_plan_contable(self, empresa_id, cuentas):
        return self._request("POST", f"/api/v1/empresas/{empresa_id}/plan-contable/vaciar", json={"cuentas": cuentas})

    def eliminar_cuenta(self, empresa_id, cuenta):
        return self._request("POST", f"/api/v1/empresas/{empresa_id}/plan-contable/{cuenta['codigo']}/eliminar", json=cuenta)

    def editar_cuenta(self, empresa_id, cuenta):
        return self._request("PUT", f"/api/v1/empresas/{empresa_id}/plan-contable/{cuenta['codigo']}", json=cuenta)

    def consultar_clasificaciones(self, empresa_id, libro, periodo):
        return self._request("GET", f"/api/v1/empresas/{empresa_id}/clasificacion-contable/{libro}/{periodo}")

    def asignar_cuenta(self, empresa_id, libro, periodo, documentos, cuenta):
        return self._request("PUT", f"/api/v1/empresas/{empresa_id}/clasificacion-contable/{libro}/{periodo}",
                             json={"documentos": documentos, "cuenta": cuenta})

    def comprobantes_contables(self, empresa_id, libro, periodo):
        return self._request("GET", f"/api/v1/empresas/{empresa_id}/comprobantes-contables/{libro}/{periodo}")

    def consultar_libro_diario(self, empresa_id, periodo):
        return self._request("GET", f"/api/v1/empresas/{empresa_id}/libro-diario/{periodo}",
                             timeout=max(self.timeout, 90))

    def consultar_informes_contables(self, empresa_id, desde, hasta):
        return self._request("GET", f"/api/v1/empresas/{empresa_id}/informes-contables",
                             params={"desde": desde, "hasta": hasta}, timeout=max(self.timeout, 90))

    def consultar_cartera(self, empresa_id, operacion, al):
        return self._request("GET", f"/api/v1/empresas/{empresa_id}/cartera",
                             params={"operacion": operacion, "al": al}, timeout=max(self.timeout, 90))

    def detalle_cartera(self, empresa_id, asiento_id, al):
        return self._request("GET", f"/api/v1/empresas/{empresa_id}/cartera/{asiento_id}",
                             params={"al": al}, timeout=max(self.timeout, 90))

    def registrar_cartera(self, empresa_id, asiento_id, datos, reverso_id=None):
        path = f"/api/v1/empresas/{empresa_id}/cartera/{asiento_id}/movimientos"
        if reverso_id is not None:
            path += f"/{reverso_id}/reversar"
        return self._request("POST", path, json=datos, timeout=max(self.timeout, 90))

    def preparar_diario(self, empresa_id, periodo, datos):
        return self._request("POST", f"/api/v1/empresas/{empresa_id}/libro-diario/{periodo}/previsualizar",
                             json=datos, timeout=max(self.timeout, 90))

    def confirmar_diario(self, empresa_id, periodo, datos):
        return self._request("POST", f"/api/v1/empresas/{empresa_id}/libro-diario/{periodo}/confirmar",
                             json=datos, timeout=max(self.timeout, 90))

    def importar_consulta_sire(self, empresa_id, consulta, *, huella=None, seleccion=None):
        accion = "previsualizar" if huella is None else "confirmar"
        data = {"origen": consulta.origen, "ticket": consulta.ticket or "", "soles": "true"}
        if huella is not None:
            data.update(huella=huella, seleccion=json.dumps(seleccion))
        return self._request("POST",
            f"/api/v1/empresas/{empresa_id}/sire-importacion/{consulta.libro}/{consulta.periodo}/{accion}",
            data=data, files={"archivo": ("registro.bin", consulta.paquete, "application/octet-stream")},
            timeout=max(self.timeout, 180))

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
        """Envía Client Secret, Usuario SOL y Clave SOL; Client ID se obtiene de MySQL."""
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

    def solicitar_propuesta_sire(self, empresa_id, libro, periodo):
        return self._request("POST",
            f"/api/v1/empresas/{empresa_id}/sunat/sire/{libro}/{periodo}/propuesta/tickets",
            timeout=max(self.timeout, 90))

    def consultar_propuesta_sire(self, empresa_id, libro, periodo, ticket):
        return self._request("GET",
            f"/api/v1/empresas/{empresa_id}/sunat/sire/{libro}/{periodo}/propuesta/tickets/{ticket}",
            timeout=max(self.timeout, 180))

    def solicitar_registro_rvie(self, empresa_id, periodo):
        return self._request("POST",
            f"/api/v1/empresas/{empresa_id}/sunat/sire/rvie/{periodo}/registro/tickets",
            timeout=max(self.timeout, 90))

    def consultar_registro_rvie(self, empresa_id, periodo, ticket):
        return self._request("GET",
            f"/api/v1/empresas/{empresa_id}/sunat/sire/rvie/{periodo}/registro/tickets/{ticket}",
            timeout=max(self.timeout, 180))

    def solicitar_registro_rce(self, empresa_id, periodo, moneda="PEN"):
        return self._request("POST",
            f"/api/v1/empresas/{empresa_id}/sunat/sire/rce/{periodo}/registro/tickets",
            params={"moneda": moneda}, timeout=max(self.timeout, 90))

    def consultar_registro_rce(self, empresa_id, periodo, ticket):
        return self._request("GET",
            f"/api/v1/empresas/{empresa_id}/sunat/sire/rce/{periodo}/registro/tickets/{ticket}",
            timeout=max(self.timeout, 180))

    def asignar_periodo_comprobante(self, empresa_id, comprobante_id, periodo):
        return self._request("PATCH", f"/api/v1/empresas/{empresa_id}/comprobantes/{comprobante_id}",
                             json={"periodo_tributario": periodo})

    def preparar_operacion_sire(self, empresa_id, libro, periodo, accion, correlativo=1):
        return self._request("POST", f"/api/v1/empresas/{empresa_id}/sunat/sire/{libro}/{periodo}/operaciones",
                             json={"accion": accion, "correlativo": correlativo}, timeout=max(self.timeout, 90))

    def listar_operaciones_sire(self, empresa_id, libro, periodo):
        return self._request("GET", f"/api/v1/empresas/{empresa_id}/sunat/sire/{libro}/{periodo}/operaciones")

    def revisar_operacion_sire(self, empresa_id, libro, periodo, operacion_id):
        return self._request("POST", f"/api/v1/empresas/{empresa_id}/sunat/sire/{libro}/{periodo}/operaciones/{operacion_id}/revisar",
                             timeout=max(self.timeout, 90))

    def ejecutar_operacion_sire(self, empresa_id, libro, periodo, operacion_id, confirmacion, huella, huella_archivo=None):
        raise SunatApiError("Envíos bloqueados en esta rama. Solo consulta y preparación local SIRE.")

    def guardar_datos_sire(self, empresa_id, comprobante_id, datos):
        return self._request("PATCH", f"/api/v1/empresas/{empresa_id}/comprobantes/{comprobante_id}",
                             json={"datos_sire": datos})

    def descargar_archivo_sire(self, empresa_id, libro, periodo, operacion_id):
        return self._request("GET", f"/api/v1/empresas/{empresa_id}/sunat/sire/{libro}/{periodo}/operaciones/{operacion_id}/archivo",
                             timeout=max(self.timeout, 180))

    def descargar_reporte_sire(self, empresa_id, libro, periodo, operacion_id, indice):
        return self._request("GET", f"/api/v1/empresas/{empresa_id}/sunat/sire/{libro}/{periodo}/operaciones/{operacion_id}/reportes/{indice}",
                             timeout=max(self.timeout, 180))

    def seguimiento_operacion_sire(self, empresa_id, libro, periodo, operacion_id):
        return self._request("POST", f"/api/v1/empresas/{empresa_id}/sunat/sire/{libro}/{periodo}/operaciones/{operacion_id}/seguimiento",
                             timeout=max(self.timeout, 90))

    def eventos_operacion_sire(self, empresa_id, libro, periodo, operacion_id):
        return self._request("GET", f"/api/v1/empresas/{empresa_id}/sunat/sire/{libro}/{periodo}/operaciones/{operacion_id}/eventos")

    def obtener_empresa(self, empresa_id):
        return self._request("GET", f"/api/v1/empresas/{empresa_id}")

    def comparar_propuesta_archivo(self, empresa_id, libro, periodo, filename, contenido):
        return self._request("POST",
            f"/api/v1/empresas/{empresa_id}/sunat/sire/{libro}/{periodo}/propuesta/comparar-archivo",
            files={"archivo": (Path(filename).name, contenido, "application/octet-stream")},
            timeout=max(self.timeout, 90))

    def obtener_configuracion_cpe(self, empresa_id: int) -> dict:
        return self._request("GET", f"/api/v1/empresas/{empresa_id}/sunat/consulta-cpe/configuracion")

    def configurar_cpe(self, empresa_id: int, datos: dict) -> dict:
        return self._request(
            "PUT", f"/api/v1/empresas/{empresa_id}/sunat/consulta-cpe/configuracion",
            json=datos, timeout=max(self.timeout, 60),
        )

    def consultar_validez_cpe(self, empresa_id: int, datos: dict) -> dict:
        return self._request(
            "POST",
            f"/api/v1/empresas/{empresa_id}/sunat/consulta-cpe",
            json=datos,
            timeout=max(self.timeout, 150),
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


    def previsualizar_importacion(
        self, empresa_id: int, filename: str, contenido: bytes
    ) -> dict:
        return self._enviar_importacion(
            empresa_id, "previsualizar", filename, contenido
        )

    def confirmar_importacion(
        self, empresa_id: int, filename: str, contenido: bytes, filas: list[int]
    ) -> dict:
        if not filas or any(type(fila) is not int or fila < 2 for fila in filas):
            raise SunatApiError("Debes autorizar al menos una fila válida.")
        return self._enviar_importacion(
            empresa_id, "confirmar", filename, contenido,
            data={"filas_autorizadas": json.dumps(filas)},
        )

    def _enviar_importacion(
        self, empresa_id: int, accion: str, filename: str, contenido: bytes, **kwargs,
    ) -> dict:
        extension = Path(filename).suffix.lower()
        mime = {
            ".csv": "text/csv",
            ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        }.get(extension)
        if mime is None:
            raise SunatApiError("Selecciona un archivo CSV o XLSX.")
        return self._request(
            "POST",
            f"/api/v1/empresas/{empresa_id}/comprobantes/importacion/{accion}",
            files={"archivo": (Path(filename).name, contenido, mime)},
            timeout=max(self.timeout, 90),
            **kwargs,
        )
