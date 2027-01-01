"""Adaptador Qt del motor experimental; no toca widgets desde el hilo."""
from time import monotonic

from PySide6.QtCore import QThread, Signal

from desktop.app.services.buzon_motor import (
    MotorBuzonError, BuzonCancelado, consultar_buzon,
)


class BuzonWorker(QThread):
    progreso = Signal(object)

    def __init__(self, credenciales, *, empresa_id, ruc, navegador="msedge",
                 visible=False, vence=0.0, parent=None):
        super().__init__(parent)
        self._credenciales = credenciales
        self._empresa_id = empresa_id
        self._ruc = ruc
        self._navegador = navegador
        self._visible = visible
        self._vence = vence
        self._recuperacion = None
        self.resultado = None
        self.error = None
        self.cancelado = False
        self.completadas = 0

    def _informar(self, evento):
        self.completadas = evento.completadas
        self.progreso.emit(evento)

    def run(self):
        try:
            self.resultado = consultar_buzon(
                self._credenciales, empresa_id=self._empresa_id, ruc=self._ruc,
                navegador=self._navegador, visible=self._visible,
                emitir=self._informar, cancelado=self.isInterruptionRequested,
                conservar_reset_inicial=not self._visible and monotonic() < self._vence,
            )
        except BuzonCancelado:
            self.cancelado = True
            self.error = "Consulta del Buzón cancelada."
        except MotorBuzonError as error:
            self.error = str(error)
            if (error.reintento_visible and not self._visible and monotonic() < self._vence
                    and not self.isInterruptionRequested()
                    and self._credenciales.usuario_sol and self._credenciales.clave_sol):
                # Transferencia, no copia: únicamente si no se alcanzó
                # siquiera el formulario SOL.
                self._recuperacion = self._credenciales
                self._credenciales = None
        except Exception:
            self.error = "Buzón: error inesperado; no se muestran datos privados."
        finally:
            if self._credenciales is not None:
                self._credenciales.invalidar()
                self._credenciales = None

    def retirar_recuperacion(self):
        """Solo después de finished. Mantiene la caducidad original."""
        datos = self._recuperacion
        self._recuperacion = None
        if datos is not None and (monotonic() >= self._vence or self.isInterruptionRequested()):
            datos.invalidar()
            datos = None
        return datos, self._vence

    def descartar_recuperacion(self):
        datos, _ = self.retirar_recuperacion()
        if datos is not None:
            datos.invalidar()
