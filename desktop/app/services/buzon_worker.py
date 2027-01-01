"""Adaptador Qt del motor experimental; no toca widgets desde el hilo."""
from PySide6.QtCore import QThread, Signal

from desktop.app.services.buzon_motor import (
    MotorBuzonError, BuzonCancelado, consultar_buzon,
)


class BuzonWorker(QThread):
    progreso = Signal(object)

    def __init__(self, credenciales, *, empresa_id, ruc, navegador="msedge",
                 visible=False, parent=None):
        super().__init__(parent)
        self._credenciales = credenciales
        self._empresa_id = empresa_id
        self._ruc = ruc
        self._navegador = navegador
        self._visible = visible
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
            )
        except BuzonCancelado:
            self.cancelado = True
            self.error = "Consulta del Buzón cancelada."
        except MotorBuzonError as error:
            self.error = str(error)
        except Exception:
            self.error = "Buzón: error inesperado; no se muestran datos privados."
        finally:
            self._credenciales.invalidar()
            self._credenciales = None
