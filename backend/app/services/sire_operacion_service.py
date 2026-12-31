"""Preparación y bitácora SIRE. Los envíos tributarios están bloqueados en esta rama.

El transporte histórico se conserva para pruebas simuladas y una eventual
implementación futura autorizada; no es accesible desde la API ni por el .env.
"""
from datetime import datetime, timedelta, timezone
from base64 import b64encode
import re
from hashlib import sha256
import json
from uuid import uuid4

import requests
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from backend.app.core.config import settings
from backend.app.models.sire_operacion import SireOperacion, SireEvento
from backend.app.services.sire_conciliacion_service import (
    BASE, LIBROS, MASIVO, SireConciliacionService, validar_periodo, validar_ticket,
)
from backend.app.services.sunat_api_service import SunatApiError
from backend.app.services.comprobante_service import ConflictError
from backend.app.services.sire_archivo import ArchivoInvalido, generar_archivo
from backend.app.services.sire_tus import PROCESOS, cargar_zip_propuesta

VIGENCIA = timedelta(minutes=15)
ACCIONES = {"ACEPTAR", "COMPLEMENTAR", "REEMPLAZAR"}


def proceso(libro, accion):
    return "2" if accion == "ACEPTAR" else PROCESOS.get((libro, accion))


def clave_reserva(empresa_id, ruc, libro, periodo):
    # Conserva la clave histórica :ACEPTAR para evitar carreras con reservas
    # anteriores. La misma clave protege las tres acciones, no solo aceptación.
    return f"{empresa_id}:{ruc}:{libro}:{periodo}:ACEPTAR"


def utc():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def huella_comparacion(comparacion):
    return sha256(json.dumps(comparacion, ensure_ascii=False, sort_keys=True,
                             separators=(",", ":")).encode("utf-8")).hexdigest()


def periodo_no_presentado(respuesta, periodo):
    """Exigir el período mensual exacto, código y descripción; no inferir por año."""
    def filas(value):
        if isinstance(value, list):
            for row in value:
                yield from filas(row)
        elif isinstance(value, dict):
            if "perTributario" in value:
                yield value
            else:
                for k in ("lisEjercicios", "ejercicios", "lisPeriodos", "periodos"):
                    if k in value:
                        yield from filas(value[k])
    coincidencias = [r for r in filas(respuesta) if str(r.get("perTributario")) == periodo]
    return (len(coincidencias) == 1 and str(coincidencias[0].get("codEstado")) == "03"
            and str(coincidencias[0].get("desEstado", "")).strip().casefold() == "no presentado")


def _solicitar_aceptacion(*args, **kwargs):
    raise SunatApiError("Aceptación real bloqueada. Solo consulta y preparación SIRE.", 403)


def enviar_habilitado():
    # Decisión de alcance de esta rama: ni siquiera .env=true habilita mutaciones.
    return False


class SireOperacionService(SireConciliacionService):
    def _contexto(self, empresa_id, libro, periodo):
        if libro not in LIBROS:
            raise ValueError("Libro no reconocido.")
        validar_periodo(periodo)
        return self._obtener_empresa_activa(empresa_id)

    def _verificar_periodo(self, empresa_id, libro, periodo):
        if not periodo_no_presentado(self.consultar_periodos_sire(empresa_id, libro), periodo):
            raise ConflictError("SUNAT debe informar el período mensual como No Presentado (03).")

    def _operacion(self, empresa_id, libro, periodo, operacion_id):
        empresa = self._contexto(empresa_id, libro, periodo)
        op = self.db.scalar(select(SireOperacion).where(
            SireOperacion.id == operacion_id, SireOperacion.empresa_id == empresa_id,
            SireOperacion.libro == libro, SireOperacion.periodo == periodo,
            SireOperacion.ruc == empresa.ruc))
        if op is None:
            raise LookupError("No se encontró la operación de esta empresa, libro y período.")
        return op

    def _evento(self, op, estado, codigo=None):
        op.estado = estado
        op.codigo_sunat = codigo
        op.fecha_actualizacion = utc()
        self.db.flush()  # El registro padre debe existir antes de la FK del evento.
        self.db.add(SireEvento(operacion_id=op.id, estado=estado, codigo_sunat=codigo, fecha_utc=utc()))
        self.db.commit()

    def _datos(self, op):
        result = {k: getattr(op, k) for k in (
            "id", "empresa_id", "ruc", "libro", "periodo", "accion", "estado",
            "ticket_revision", "ticket_operacion", "huella", "cantidad", "codigo_sunat",
            "correlativo", "archivo", "errores_archivo")}
        for k in ("fecha_creacion", "fecha_revision", "fecha_envio", "fecha_actualizacion"):
            d = getattr(op, k)
            result[k] = d.replace(tzinfo=timezone.utc).isoformat() if d else None
        result["envio_habilitado"] = bool(enviar_habilitado() and (
            op.accion == "ACEPTAR" or settings.SIRE_CARGA_HABILITADA))
        result["confirmacion"] = f"{op.accion} {op.ruc} {op.libro.upper()} {op.periodo}"
        if op.libro == "rce":
            result["confirmacion"] += " SIN NO DOMICILIADOS"
        if op.accion == "COMPLEMENTAR":
            result["confirmacion"] += " ARCHIVO REVISADO"
        elif op.accion == "REEMPLAZAR":
            result["confirmacion"] += " LIBRO COMPLETO PVSIRE VALIDADO"
        return result

    def listar(self, empresa_id, libro, periodo):
        empresa = self._contexto(empresa_id, libro, periodo)
        operaciones = self.db.scalars(select(SireOperacion).where(
            SireOperacion.empresa_id == empresa_id, SireOperacion.libro == libro,
            SireOperacion.periodo == periodo, SireOperacion.ruc == empresa.ruc)
            .order_by(SireOperacion.fecha_creacion.desc()).limit(100)).all()
        return [self._datos(op) for op in operaciones]

    def eventos(self, empresa_id, libro, periodo, operacion_id):
        op = self._operacion(empresa_id, libro, periodo, operacion_id)
        events = self.db.scalars(select(SireEvento).where(SireEvento.operacion_id == op.id)
                                 .order_by(SireEvento.id)).all()
        return [dict(estado=e.estado, codigo_sunat=e.codigo_sunat,
                     fecha_utc=e.fecha_utc.replace(tzinfo=timezone.utc).isoformat()) for e in events]

    def preparar(self, empresa_id, libro, periodo, accion, correlativo=1):
        empresa = self._contexto(empresa_id, libro, periodo)
        if accion not in ACCIONES:
            raise ValueError("Acción SIRE no reconocida.")
        if type(correlativo) is not int or not 1 <= correlativo <= 99:
            raise ValueError("Correlativo de carga fuera de 01–99.")
        self._verificar_periodo(empresa_id, libro, periodo)
        # No enviar si ya existe un intento, incluso si se perdió su respuesta.
        clave = clave_reserva(empresa_id, empresa.ruc, libro, periodo)
        if self.db.scalar(select(SireOperacion.id).where(SireOperacion.clave_envio == clave)):
            raise ConflictError("Ya existe un intento de operación para este libro y período. Consulta su historial.")
        op = SireOperacion(id=str(uuid4()), empresa_id=empresa_id, ruc=empresa.ruc, libro=libro,
                           periodo=periodo, accion=accion, correlativo=correlativo, estado="PREPARANDO", fecha_creacion=utc(),
                           fecha_actualizacion=utc())
        self.db.add(op)
        self._evento(op, "PREPARANDO")
        try:
            result = self.solicitar(empresa_id, libro, periodo)
            if result.get("listo") or not result.get("ticket"):
                self._evento(op, "SIN_MOVIMIENTO_NO_HABILITADO")
            else:
                op.ticket_revision = validar_ticket(result["ticket"])
                self._evento(op, "REVISION_PENDIENTE")
        except (SunatApiError, ValueError):
            self._evento(op, "ERROR_REVISION")
            raise
        return self._datos(op)

    def _transicion_revision(self, op, estado, **valores):
        cambio = self.db.execute(update(SireOperacion).where(
            SireOperacion.id == op.id, SireOperacion.estado.in_(("REVISION_PENDIENTE", "LISTO", "ARCHIVO_OBSERVADO")),
            SireOperacion.clave_envio.is_(None)).values(
            estado=estado, fecha_actualizacion=utc(), **valores))
        if cambio.rowcount != 1:
            self.db.rollback()
            raise ConflictError("La revisión cambió o se inició un envío. Consulta el historial.")
        self.db.add(SireEvento(operacion_id=op.id, estado=estado, fecha_utc=utc()))
        self.db.commit()
        self.db.refresh(op)

    def revisar(self, empresa_id, libro, periodo, operacion_id):
        op = self._operacion(empresa_id, libro, periodo, operacion_id)
        if op.estado not in ("REVISION_PENDIENTE", "LISTO", "ARCHIVO_OBSERVADO"):
            return self._datos(op)
        if utc() - op.fecha_creacion > VIGENCIA:
            self._transicion_revision(op, "REVISION_VENCIDA")
            return self._datos(op)
        result = self.consultar(empresa_id, libro, periodo, op.ticket_revision)
        if not result.get("listo"):
            return self._datos(op)
        comparacion = result["comparacion"]
        if not comparacion["total_sunat"]:
            self._transicion_revision(op, "SIN_MOVIMIENTO_NO_HABILITADO")
            return self._datos(op)
        huella = huella_comparacion(comparacion)
        if op.accion == "ACEPTAR":
            self._transicion_revision(op, "LISTO", huella=huella,
                                      cantidad=comparacion["total_sunat"], fecha_revision=utc())
        else:
            try:
                paquete = self._generar(op, comparacion)
            except ArchivoInvalido as exc:
                self._transicion_revision(op, "ARCHIVO_OBSERVADO", huella=None, archivo=None,
                    cantidad=None, errores_archivo=exc.errores, fecha_revision=utc())
            except ValueError as exc:
                self._transicion_revision(op, "ARCHIVO_OBSERVADO", huella=None, archivo=None,
                    cantidad=None, errores_archivo=[str(exc)], fecha_revision=utc())
            else:
                self._transicion_revision(op, "LISTO", huella=huella, archivo=paquete.resumen(),
                    cantidad=paquete.cantidad, errores_archivo=None, fecha_revision=utc())
        return dict(self._datos(op), comparacion=comparacion)

    def _generar(self, op, comparacion):
        empresa = self._contexto(op.empresa_id, op.libro, op.periodo)
        return generar_archivo(comparacion, op.ruc, empresa.razon_social, op.libro,
                               op.periodo, op.accion, op.correlativo)

    def _verificar_archivo(self, op, comparacion):
        if not op.archivo:
            raise ConflictError("No hay un manifiesto de carga validado.")
        try:
            paquete = self._generar(op, comparacion)
        except ValueError as exc:
            raise ConflictError("Los datos del archivo cambiaron o ya no son válidos.") from exc
        if paquete.resumen() != op.archivo:
            raise ConflictError("El archivo cambió. Prepara una nueva revisión.")
        return paquete

    def descargar_archivo(self, empresa_id, libro, periodo, operacion_id):
        op = self._operacion(empresa_id, libro, periodo, operacion_id)
        if op.accion == "ACEPTAR" or op.estado != "LISTO" or utc() - op.fecha_creacion > VIGENCIA:
            raise ConflictError("Se necesita una revisión de archivo vigente y lista.")
        result = self.consultar(empresa_id, libro, periodo, op.ticket_revision)
        if not result.get("listo") or huella_comparacion(result["comparacion"]) != op.huella:
            raise ConflictError("La comparación cambió; vuelve a revisar.")
        paquete = self._verificar_archivo(op, result["comparacion"])
        return dict(paquete.resumen(), archivo_b64=b64encode(paquete.contenido).decode("ascii"))

    def ejecutar(self, empresa_id, libro, periodo, operacion_id, confirmacion, huella, huella_archivo=None):
        if not enviar_habilitado():
            raise ConflictError("Envíos bloqueados en esta rama. Solo consulta y preparación local SIRE.")
        op = self._operacion(empresa_id, libro, periodo, operacion_id)
        if op.accion != "ACEPTAR" and not settings.SIRE_CARGA_HABILITADA:
            raise ConflictError("Carga de archivos desactivada; valida el formato antes de habilitarla.")
        if op.accion not in ACCIONES or op.estado != "LISTO":
            raise ConflictError("La operación no está lista o ya fue intentada.")
        if confirmacion != self._datos(op)["confirmacion"] or not op.huella or huella != op.huella:
            raise ValueError("La confirmación o la huella de revisión no coincide.")
        if utc() - op.fecha_creacion > VIGENCIA:
            self._transicion_revision(op, "REVISION_VENCIDA")
            raise ConflictError("La revisión venció; solicita otra propuesta.")
        self._verificar_periodo(empresa_id, libro, periodo)
        result = self.consultar(empresa_id, libro, periodo, op.ticket_revision)
        if not result.get("listo") or huella_comparacion(result["comparacion"]) != huella:
            raise ConflictError("Cambió la comparación. Vuelve a revisar los registros antes del envío.")
        paquete = None
        if op.accion != "ACEPTAR":
            paquete = self._verificar_archivo(op, result["comparacion"])
            if huella_archivo != op.archivo["sha256"]:
                raise ValueError("Confirma la huella exacta del ZIP revisado.")
        token = self.oauth.obtener_token(empresa_id, "sire").access_token
        if utc() - op.fecha_creacion > VIGENCIA:
            raise ConflictError("La revisión venció; solicita otra propuesta.")
        clave = clave_reserva(empresa_id, op.ruc, libro, periodo)
        # Reserva atómica antes de la llamada externa. La clave única también
        # impide dos operaciones distintas para la misma aceptación.
        try:
            updated = self.db.execute(update(SireOperacion).where(
                SireOperacion.id == op.id, SireOperacion.estado == "LISTO",
                SireOperacion.huella == huella, SireOperacion.clave_envio.is_(None)).values(
                estado="ENVIANDO", clave_envio=clave, fecha_envio=utc(), fecha_actualizacion=utc()))
            if updated.rowcount != 1:
                self.db.rollback()
                raise ConflictError("La operación ya fue procesada o cambió.")
            self.db.add(SireEvento(operacion_id=op.id, estado="ENVIANDO", fecha_utc=utc()))
            self.db.commit()
        except IntegrityError as exc:
            self.db.rollback()
            raise ConflictError("Ya existe un intento de envío para este libro y período.") from exc
        self.db.refresh(op)
        if paquete is not None:
            try:
                op.ticket_operacion = cargar_zip_propuesta(token, op.ruc, libro, periodo, op.accion,
                                                            paquete.nombre, paquete.contenido)
            except (SunatApiError, ValueError):
                self._evento(op, "RESULTADO_INCIERTO")
                return self._datos(op)
            self._evento(op, "TICKET_RECIBIDO")
            return self._datos(op)
        endpoint = "rvie/propuesta/web/propuesta" if libro == "rvie" else "rce/propuesta/web/registroslibros"
        accion = "aceptapropuesta" if libro == "rvie" else "aceptarpropuesta"
        try:
            response = _solicitar_aceptacion(f"{BASE}/{endpoint}/{periodo}/{accion}", headers={
                "Authorization": f"Bearer {token}", "Accept": "application/json",
                "Content-Type": "application/json"}, timeout=(5, 30), allow_redirects=False)
            if not 200 <= response.status_code < 300:
                # Ante 4xx/5xx, incluso si se perdió la respuesta posterior a
                # una mutación, bloquear reenvíos y exigir verificación directa.
                self._evento(op, "RESULTADO_INCIERTO", str(response.status_code))
                return self._datos(op)
            body = response.json()
            op.ticket_operacion = validar_ticket(str(body["numTicket"]))
        except (SunatApiError, requests.RequestException, ValueError, KeyError, TypeError):
            self._evento(op, "RESULTADO_INCIERTO")
            return self._datos(op)
        self._evento(op, "TICKET_RECIBIDO")
        return self._datos(op)

    def seguimiento(self, empresa_id, libro, periodo, operacion_id):
        op = self._operacion(empresa_id, libro, periodo, operacion_id)
        if not op.ticket_operacion or proceso(libro, op.accion) is None:
            return self._datos(op)
        record, _ = self._ticket_operacion(op)
        if record is None:
            return self._datos(op)
        codigo = str(record.get("codEstadoProceso") or "").zfill(2)
        if not codigo.isdigit() or len(codigo) != 2:
            raise SunatApiError("Estado de ticket no reconocido.")
        estado = "TERMINADO_VERIFICAR" if codigo == "06" else "TICKET_RECIBIDO"
        if op.estado != estado or op.codigo_sunat != codigo:
            self._evento(op, estado, codigo)
        reportes = self._reportes(record)
        descripcion = str(record.get("desEstadoProceso") or "")[:120]
        return dict(self._datos(op), descripcion_sunat=descripcion, reportes=reportes)

    def _ticket_operacion(self, op):
        empresa_id, libro, periodo = op.empresa_id, op.libro, op.periodo
        token = self.oauth.obtener_token(empresa_id, "sire").access_token
        result = self._request_json(empresa_id, "sire", "GET", f"{MASIVO}/consultaestadotickets",
            token, params={"perIni": periodo, "perFin": periodo, "page": 1, "perPage": 20,
                           "numTicket": op.ticket_operacion, "codLibro": LIBROS[libro], "codOrigenEnvio": "2"})
        registros = result.get("registros") if isinstance(result, dict) else None
        if not isinstance(registros, list):
            raise SunatApiError("La respuesta de seguimiento no tiene formato válido.")
        matches = [r for r in registros if isinstance(r, dict)
                   and str(r.get("numTicket")) == op.ticket_operacion
                   and str(r.get("perTributario")) == periodo
                   and str(r.get("codProceso")) == proceso(libro, op.accion)
                   and (r.get("codLibro") is None or str(r["codLibro"]) == LIBROS[libro])]
        if len(matches) != 1:
            return None, token
        return matches[0], token

    @staticmethod
    def _reportes(record):
        reportes = record.get("archivoReporte") or []
        if not isinstance(reportes, list) or len(reportes) > 100:
            raise SunatApiError("Metadatos de reportes no reconocidos.")
        resultado, nombres = [], set()
        for r in reportes:
            if not isinstance(r, dict):
                raise SunatApiError("Metadatos de reporte no reconocidos.")
            nombre = r.get("nomArchivoReporte")
            tipo = r.get("codTipoArchivoReporte", r.get("codTipoAchivoReporte"))
            if (not isinstance(nombre, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,180}", nombre)
                    or nombre.startswith(".") or nombre in nombres
                    or (tipo is not None and not re.fullmatch(r"[0-9]{1,3}", str(tipo)))):
                raise SunatApiError("Nombre o tipo de reporte de SUNAT no reconocido.")
            nombres.add(nombre)
            resultado.append({"nombre": nombre, "tipo": "null" if tipo is None else str(tipo)})
        return resultado

    def descargar_reporte(self, empresa_id, libro, periodo, operacion_id, indice):
        op = self._operacion(empresa_id, libro, periodo, operacion_id)
        if not op.ticket_operacion:
            raise ConflictError("La operación todavía no tiene ticket de envío.")
        record, token = self._ticket_operacion(op)
        if record is None or str(record.get("codEstadoProceso") or "").zfill(2) != "06":
            raise ConflictError("El ticket de esta operación aún no terminó.")
        reportes = self._reportes(record)
        if not 0 <= indice < len(reportes):
            raise ValueError("Reporte no disponible.")
        reporte = reportes[indice]
        from backend.app.services.sire_conciliacion_service import MAX_ARCHIVO
        contenido = self._request_binary(empresa_id, f"{MASIVO}/archivoreporte", token, {
            "nomArchivoReporte": reporte["nombre"], "codTipoArchivoReporte": reporte["tipo"],
            "codLibro": LIBROS[libro], "perTributario": periodo,
            "codProceso": proceso(libro, op.accion), "numTicket": op.ticket_operacion}, MAX_ARCHIVO)
        return dict(reporte, archivo_b64=b64encode(contenido).decode("ascii"))
