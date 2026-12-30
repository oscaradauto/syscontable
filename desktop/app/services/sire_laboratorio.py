"""Laboratorio de desarrollo: no utiliza URL API, credenciales ni banderas de envío.

Usa las entidades y los servicios de preparación reales, pero SQLite en
memoria y una propuesta ficticia. No instancia un cliente HTTP ni OAuth.
No se expone como endpoint de la API de producción.
"""
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import RLock

from sqlalchemy import DefaultClause, MetaData, create_engine, text
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from backend.app.models import Empresa, Comprobante, SireOperacion, SireEvento, AsientoContable, LineaAsiento
from backend.app.schemas.comprobante import ComprobanteCreate
from backend.app.services.comprobante_service import ComprobanteService, ConflictError
from backend.app.services.sire_operacion_service import SireOperacionService
from backend.app.services.sunat_api_service import SunatApiError as ErrorBackend
from desktop.app.services.sunat_api_client import SunatApiError

EMPRESA_ID = 1
RUC = "20999999990"  # Identificadores sintéticos, no se consultan en SUNAT.
CONTRAPARTE = "20999999981"
PERIODO = "202611"
ESCENARIOS = ("valido", "observado", "sin_locales")


def _propuesta(libro):
    """Fixture de entrada independiente del generador de archivos de carga."""
    def linea(numero):
        campos = [""] * (50 if libro == "rvie" else 76)
        campos[:8] = [RUC, "EMPRESA FICTICIA DE LABORATORIO", PERIODO,
                      "CAR-SIMULADO", "10/11/2026", "", "01", "0001"]
        if libro == "rvie":
            campos[8:13] = [numero, "", "6", CONTRAPARTE, "CONTRAPARTE FICTICIA"]
            campos[14], campos[16], campos[25], campos[26] = "100.00", "18.00", "118.00", "PEN"
        else:
            campos[9:14] = [numero, "", "6", CONTRAPARTE, "CONTRAPARTE FICTICIA"]
            campos[14], campos[15], campos[24], campos[25] = "100.00", "18.00", "118.00", "PEN"
        return "|".join(campos) + "|\r\n"
    return (linea("1") + linea("3")).encode("utf-8")


class _OperacionSimulada(SireOperacionService):
    def __init__(self, db, laboratorio):
        # Deliberadamente no llamar al constructor con OAuth.
        self.db = db
        self.laboratorio = laboratorio

    def _contexto(self, empresa_id, libro, periodo):
        if (empresa_id, libro, periodo) != (EMPRESA_ID, self.laboratorio.libro, PERIODO):
            raise ValueError("Contexto ajeno al escenario de laboratorio.")
        return super()._contexto(empresa_id, libro, periodo)

    def consultar_periodos_sire(self, empresa_id, libro):
        self._contexto(empresa_id, libro, PERIODO)
        return [{"numEjercicio": PERIODO[:4], "lisPeriodos": [
            {"perTributario": PERIODO, "codEstado": "03", "desEstado": "No Presentado"}]}]

    def solicitar(self, empresa_id, libro, periodo):
        self._contexto(empresa_id, libro, periodo)
        lab = self.laboratorio
        ticket = f"{PERIODO}{len(lab.tickets)+1:06d}"
        lab.tickets[ticket] = 0
        return {"ticket": ticket, "estado": "Solicitado (simulado)", "listo": False}

    def consultar(self, empresa_id, libro, periodo, ticket):
        empresa = self._contexto(empresa_id, libro, periodo)
        lab = self.laboratorio
        if ticket not in lab.tickets:
            raise LookupError("Ticket ficticio no encontrado en esta sesión.")
        lab.tickets[ticket] += 1
        if lab.tickets[ticket] == 1:
            return {"ticket": ticket, "estado": "En proceso (simulado)", "listo": False}
        return {"ticket": ticket, "estado": "Terminado (simulado)", "listo": True,
                "comparacion": self._comparar(empresa, libro, periodo, [_propuesta(libro)])}

    def _datos(self, op):
        datos = super()._datos(op)
        datos["envio_habilitado"] = False
        datos["confirmacion"] = None
        return datos

    @staticmethod
    def _bloqueado(*args, **kwargs):
        raise ConflictError("El laboratorio no tiene acceso a SUNAT ni permite envíos.")

    ejecutar = seguimiento = descargar_reporte = _request_json = _request_binary = _bloqueado


class SireLaboratorio:
    """Adaptador local de la interfaz con base nueva por sesión; sin fallback HTTP."""
    def __init__(self, libro, escenario="valido"):
        if libro not in ("rvie", "rce") or escenario not in ESCENARIOS:
            raise ValueError("Libro o escenario inválido.")
        self.libro = libro
        self.tickets = {}
        self._lock = RLock()
        self._cerrado = False
        self._historial = TemporaryDirectory(prefix="syscontable-sire-laboratorio-")
        self.historial_dir = Path(self._historial.name)
        # Separar los archivos que el usuario decide conservar de la base e historial efímeros.
        self.export_dir = Path.home() / "syscontable-sire-PRUEBAS" / self.historial_dir.name
        self._engine = create_engine("sqlite+pysqlite:///:memory:",
                                     poolclass=StaticPool, connect_args={"check_same_thread": False})
        try:
            # Copias de tablas: solo adaptar los defaults MySQL incompatibles
            # con SQLite; no mutar los modelos de la aplicación ni sus migraciones.
            metadata = MetaData()
            for model in (Empresa, Comprobante, SireOperacion, SireEvento, AsientoContable, LineaAsiento):
                table = model.__table__.to_metadata(metadata)
                if "fecha_actualizacion" in table.c and model in (Empresa, Comprobante):
                    table.c.fecha_actualizacion.server_default = DefaultClause(text("CURRENT_TIMESTAMP"))
            with self._engine.begin() as conn:
                conn.execute(text("PRAGMA foreign_keys = ON"))
                metadata.create_all(conn)
            with Session(self._engine) as db:
                db.add(Empresa(id=EMPRESA_ID, ruc=RUC, razon_social="EMPRESA FICTICIA DE LABORATORIO", activo=True))
                db.commit()
                if escenario != "sin_locales":
                    self._sembrar(db, "1")
                    self._sembrar(db, "2", incompleto=escenario == "observado")
            self.export_dir.mkdir(parents=True, exist_ok=True)
        except Exception:
            self.close()
            raise

    def _sembrar(self, db, numero, incompleto=False):
        perfil = {"forma_emision": "FISICO", "confirmado": True}
        if self.libro == "rce":
            perfil.update(destino_rce="DG", clasificacion_rce="1")
        datos = ComprobanteCreate(
            tipo_operacion="VENTA" if self.libro == "rvie" else "COMPRA",
            tipo_comprobante="01", serie="0001", numero=numero, tipo_documento_contraparte="6",
            numero_documento_contraparte=CONTRAPARTE, razon_social_contraparte="CONTRAPARTE FICTICIA",
            fecha_emision=date(2026, 11, 10), periodo_tributario=None if incompleto else PERIODO,
            datos_sire=None if incompleto else perfil, base_gravada="100.00", igv="18.00", importe_total="118.00")
        ComprobanteService(db).create(EMPRESA_ID, datos)

    def _call(self, nombre, *args):
        with self._lock:
            if self._cerrado:
                raise SunatApiError("La sesión de laboratorio ha terminado.")
            with Session(self._engine) as db:
                try:
                    servicio = _OperacionSimulada(db, self)
                    return getattr(servicio, nombre)(*args)
                except (ValueError, LookupError, ConflictError, ErrorBackend) as exc:
                    raise SunatApiError(str(exc)) from exc

    def solicitar_propuesta_sire(self, *args):
        return self._call("solicitar", *args)

    def consultar_propuesta_sire(self, *args):
        return self._call("consultar", *args)

    def preparar_operacion_sire(self, *args):
        return self._call("preparar", *args)

    def revisar_operacion_sire(self, *args):
        return self._call("revisar", *args)

    def listar_operaciones_sire(self, *args):
        return self._call("listar", *args)

    def eventos_operacion_sire(self, *args):
        return self._call("eventos", *args)

    def descargar_archivo_sire(self, *args):
        return self._call("descargar_archivo", *args)

    def _actualizar_comprobante(self, empresa_id, comprobante_id, cambios):
        with self._lock:
            if self._cerrado or empresa_id != EMPRESA_ID:
                raise SunatApiError("Sesión o empresa de laboratorio no válida.")
            with Session(self._engine) as db:
                try:
                    service = ComprobanteService(db)
                    doc = service.get_by_id(empresa_id, comprobante_id)
                    if doc.tipo_operacion != ("VENTA" if self.libro == "rvie" else "COMPRA"):
                        raise ValueError("Comprobante de otro libro.")
                    service.update(empresa_id, comprobante_id, cambios)
                    return {"id": comprobante_id}
                except (ValueError, LookupError, ConflictError) as exc:
                    raise SunatApiError(str(exc)) from exc

    def asignar_periodo_comprobante(self, empresa_id, comprobante_id, periodo):
        if periodo != PERIODO:
            raise SunatApiError("Período ajeno al laboratorio.")
        return self._actualizar_comprobante(empresa_id, comprobante_id, {"periodo_tributario": periodo})

    def guardar_datos_sire(self, empresa_id, comprobante_id, datos):
        return self._actualizar_comprobante(empresa_id, comprobante_id, {"datos_sire": datos})

    @staticmethod
    def _bloqueado(*args, **kwargs):
        raise SunatApiError("Operación deshabilitada en laboratorio; no existe conexión con SUNAT.")

    ejecutar_operacion_sire = seguimiento_operacion_sire = descargar_reporte_sire = _bloqueado
    comparar_propuesta_archivo = obtener_empresa = _bloqueado

    def close(self):
        with self._lock:
            if not self._cerrado:
                self._cerrado = True
                self._engine.dispose()
                self._historial.cleanup()
