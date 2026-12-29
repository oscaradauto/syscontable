"""Operaciones SIRE con revisión fresca, confirmación explícita y bitácora.

Aceptar inicia el preliminar, no genera/presenta el libro. Una respuesta
ambigua nunca se reintenta: requiere conciliar el resultado en SUNAT.
"""
from datetime import datetime, timedelta, timezone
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

VIGENCIA = timedelta(minutes=15)
ENVIOS = {"ACEPTAR": "2"}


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


def enviar_habilitado():
    return settings.SIRE_ENVIO_HABILITADO and settings.API_HOST in ("127.0.0.1", "::1", "localhost")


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
            "ticket_revision", "ticket_operacion", "huella", "cantidad", "codigo_sunat")}
        for k in ("fecha_creacion", "fecha_revision", "fecha_envio", "fecha_actualizacion"):
            d = getattr(op, k)
            result[k] = d.replace(tzinfo=timezone.utc).isoformat() if d else None
        result["envio_habilitado"] = bool(enviar_habilitado())
        result["confirmacion"] = f"{op.accion} {op.ruc} {op.libro.upper()} {op.periodo}"
        if op.libro == "rce":
            result["confirmacion"] += " SIN NO DOMICILIADOS"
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

    def preparar(self, empresa_id, libro, periodo, accion):
        empresa = self._contexto(empresa_id, libro, periodo)
        if accion != "ACEPTAR":
            raise ValueError("Complementar/reemplazar requieren un archivo tributario validado; no están habilitados para envío.")
        self._verificar_periodo(empresa_id, libro, periodo)
        # No enviar si ya existe un intento, incluso si se perdió su respuesta.
        clave = f"{empresa_id}:{empresa.ruc}:{libro}:{periodo}:ACEPTAR"
        if self.db.scalar(select(SireOperacion.id).where(SireOperacion.clave_envio == clave)):
            raise ConflictError("Ya existe un intento de aceptación. Consulta su historial; no se reenviará automáticamente.")
        op = SireOperacion(id=str(uuid4()), empresa_id=empresa_id, ruc=empresa.ruc, libro=libro,
                           periodo=periodo, accion=accion, estado="PREPARANDO", fecha_creacion=utc(),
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
            SireOperacion.id == op.id, SireOperacion.estado.in_(("REVISION_PENDIENTE", "LISTO")),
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
        if op.estado not in ("REVISION_PENDIENTE", "LISTO"):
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
        self._transicion_revision(op, "LISTO", huella=huella_comparacion(comparacion),
                                  cantidad=comparacion["total_sunat"], fecha_revision=utc())
        return dict(self._datos(op), comparacion=comparacion)

    def ejecutar(self, empresa_id, libro, periodo, operacion_id, confirmacion, huella):
        op = self._operacion(empresa_id, libro, periodo, operacion_id)
        if not enviar_habilitado():
            raise ConflictError("Envíos desactivados. La revisión no modifica SUNAT.")
        if op.accion != "ACEPTAR" or op.estado != "LISTO":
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
        token = self.oauth.obtener_token(empresa_id, "sire").access_token
        if utc() - op.fecha_creacion > VIGENCIA:
            raise ConflictError("La revisión venció; solicita otra propuesta.")
        clave = f"{empresa_id}:{op.ruc}:{libro}:{periodo}:ACEPTAR"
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
            raise ConflictError("Ya existe un envío de aceptación para este período.") from exc
        self.db.refresh(op)
        endpoint = "rvie/propuesta/web/propuesta" if libro == "rvie" else "rce/propuesta/web/registroslibros"
        accion = "aceptapropuesta" if libro == "rvie" else "aceptarpropuesta"
        try:
            response = requests.post(f"{BASE}/{endpoint}/{periodo}/{accion}", headers={
                "Authorization": f"Bearer {token}", "Accept": "application/json",
                "Content-Type": "application/json"}, timeout=(5, 30), allow_redirects=False)
            if not 200 <= response.status_code < 300:
                # Ante 4xx/5xx, incluso si se perdió la respuesta posterior a
                # una mutación, bloquear reenvíos y exigir verificación directa.
                self._evento(op, "RESULTADO_INCIERTO", str(response.status_code))
                return self._datos(op)
            body = response.json()
            op.ticket_operacion = validar_ticket(str(body["numTicket"]))
        except (requests.RequestException, ValueError, KeyError, TypeError):
            self._evento(op, "RESULTADO_INCIERTO")
            return self._datos(op)
        self._evento(op, "TICKET_RECIBIDO")
        return self._datos(op)

    def seguimiento(self, empresa_id, libro, periodo, operacion_id):
        op = self._operacion(empresa_id, libro, periodo, operacion_id)
        if not op.ticket_operacion or op.accion not in ENVIOS:
            return self._datos(op)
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
                   and str(r.get("codProceso")) == ENVIOS[op.accion]
                   and (r.get("codLibro") is None or str(r["codLibro"]) == LIBROS[libro])]
        if len(matches) != 1:
            return self._datos(op)
        codigo = str(matches[0].get("codEstadoProceso") or "").zfill(2)
        if not codigo.isdigit() or len(codigo) != 2:
            raise SunatApiError("Estado de ticket no reconocido.")
        # Estado 06 significa procesamiento terminado, no acredita generación.
        estado = "TERMINADO_VERIFICAR" if codigo == "06" else "TICKET_RECIBIDO"
        if op.estado != estado or op.codigo_sunat != codigo:
            self._evento(op, estado, codigo)
        return self._datos(op)
