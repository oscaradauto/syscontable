"""Preparación local de Buzón SOL; no realiza consultas ni persiste secretos."""
from __future__ import annotations

from enum import IntEnum
from math import ceil
import re
from time import monotonic

VIGENCIA_MAXIMA_SEGUNDOS = 900


class CredencialesBuzon:
    """Entrega de uso único al futuro conector. La representación oculta secretos."""
    __slots__ = ("empresa_id", "ruc", "usuario_sol", "clave_sol")

    def __init__(self, empresa_id: int, ruc: str, usuario_sol: str, clave_sol: str):
        self.empresa_id = empresa_id
        self.ruc = ruc
        self.usuario_sol = usuario_sol
        self.clave_sol = clave_sol

    def invalidar(self):
        """Descartar referencias al usuario y clave al terminar el uso."""
        self.usuario_sol = ""
        self.clave_sol = ""

    def __repr__(self):
        return "<CredencialesBuzon: datos reservados>"

    def __reduce__(self):
        raise TypeError("Las credenciales de Buzón no se pueden serializar.")


class PreparacionBuzon:
    """Handoff en memoria asociado a una única sesión de empresa.

    En fase 1 solo se activa en laboratorio. No conserva el Client Secret,
    tokens OAuth, cookies ni referencias a los campos del formulario.
    """

    def __init__(self, empresa_id: int, ruc: str, usuario_sol: str, clave_sol: str,
                 vigencia_sire: int, *, reloj=monotonic):
        if (type(empresa_id) is not int or empresa_id <= 0
                or not re.fullmatch(r"[0-9]{11}", ruc)
                or not usuario_sol.strip() or not clave_sol.strip()
                or type(vigencia_sire) is not int or vigencia_sire <= 0):
            raise ValueError("No se pudo preparar el acceso temporal al Buzón.")
        self._credenciales = CredencialesBuzon(empresa_id, ruc, usuario_sol, clave_sol)
        self._reloj = reloj
        self._vence = reloj() + min(VIGENCIA_MAXIMA_SEGUNDOS, vigencia_sire)

    def __repr__(self):
        return "<PreparacionBuzon: datos reservados>"

    def __reduce__(self):
        raise TypeError("La preparación de Buzón no se puede serializar.")

    def invalidar(self):
        if self._credenciales is not None:
            self._credenciales.invalidar()
        self._credenciales = None

    def restante_ms(self) -> int:
        if self._credenciales is None:
            return 0
        restante = self._vence - self._reloj()
        if restante <= 0:
            self.invalidar()
            return 0
        return ceil(restante * 1000)

    def retirar(self, empresa_id: int, ruc: str) -> CredencialesBuzon:
        """Consume la preparación, incluso ante un intento de otra empresa."""
        credenciales = self._credenciales if self.restante_ms() else None
        if (credenciales is None or credenciales.empresa_id != empresa_id
                or credenciales.ruc != ruc):
            self.invalidar()
            raise ValueError("La preparación del Buzón no está disponible. Conecta SUNAT nuevamente.")
        self._credenciales = None
        return credenciales


def preparar_desde_sire(resultado: dict, empresa_id: int, ruc: str,
                        usuario_sol: str, clave_sol: str) -> PreparacionBuzon | None:
    """Solo una respuesta exitosa explícita de SIRE habilita la entrega."""
    if (not isinstance(resultado, dict) or resultado.get("estado") != "conectado"
            or resultado.get("servicio") != "sire"
            or resultado.get("ambiente") != "produccion"):
        return None
    try:
        return PreparacionBuzon(empresa_id, ruc, usuario_sol, clave_sol,
                                resultado.get("vigencia_segundos"))
    except (TypeError, ValueError):
        # Una preparación no disponible no debe interrumpir el flujo SIRE.
        return None


class EtapaBuzon(IntEnum):
    """Hitos comprobables del futuro conector, no estimaciones de duración."""
    CREDENCIALES_PREPARADAS = 1
    SESION_SOL_AUTENTICADA = 2
    VISOR_EMPRESA_VALIDADO = 3
    NOTIFICACIONES_RECUPERADAS = 4
    MENSAJES_RECUPERADOS = 5


class ProgresoBuzon:
    """Contrato para que el conector emita hitos y la UI muestre avance real."""
    total = len(EtapaBuzon)

    def __init__(self):
        self._completadas = 0
        self._fallido = False

    @property
    def completadas(self) -> int:
        return self._completadas

    @property
    def porcentaje(self) -> int:
        return self._completadas * 100 // self.total

    @property
    def terminado(self) -> bool:
        return self._completadas == self.total and not self._fallido

    def completar(self, etapa: EtapaBuzon):
        if (self._fallido or not isinstance(etapa, EtapaBuzon)
                or etapa.value != self._completadas + 1):
            raise ValueError("La etapa debe completarse una sola vez y en orden.")
        self._completadas = etapa.value

    def fallar(self):
        if self.terminado:
            raise ValueError("La operación ya terminó correctamente.")
        self._fallido = True
