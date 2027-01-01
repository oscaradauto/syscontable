"""Clasificaciones preparatorias; no modifica comprobantes ni llama a SUNAT."""
from datetime import datetime, timezone

from sqlalchemy import select, func, or_, and_, case, literal, cast, String, union_all
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.core.cuentas_contables import identidad_documento
from backend.app.core.diario import huella_json
from backend.app.core.identidad_comprobante import clave_comprobante, huella_clave
from backend.app.models.libro_diario import AsientoContable, LineaAsiento
from backend.app.models.cartera import MovimientoCartera
from backend.app.models.cuenta_contable import CuentaContable, ClasificacionContable
from backend.app.models.empresa import Empresa
from backend.app.models.comprobante import Comprobante

MAX_CUENTAS = 5000
MAX_DOCUMENTOS = 20_000


class CuentaConflictError(ValueError):
    pass


def cuenta_dict(row):
    return dict(codigo=row.codigo, nombre=row.nombre, imputable=row.imputable, activa=row.activa)


class CuentaContableService:
    def __init__(self, db: Session):
        self.db = db

    def _empresa(self, empresa_id, escribir=False):
        q = select(Empresa).where(Empresa.id == empresa_id)
        if escribir:
            # Serializa los cambios del catálogo y sus asignaciones para
            # impedir desactivar o convertir en grupo una cuenta en uso.
            q = q.with_for_update()
        e = self.db.scalar(q)
        if not e:
            raise LookupError("No se encontró la empresa.")
        if escribir and not e.activo:
            raise ValueError("La empresa está inactiva.")
        return e

    def _catalogo(self, empresa_id):
        return {r.codigo: r for r in self.db.scalars(
            select(CuentaContable).where(CuentaContable.empresa_id == empresa_id).order_by(CuentaContable.codigo))}

    def listar(self, empresa_id):
        self._empresa(empresa_id)
        return [cuenta_dict(r) for r in self._catalogo(empresa_id).values()]

    def _validar_catalogo(self, items, usados):
        if len(items) > MAX_CUENTAS:
            raise ValueError("El plan admite hasta 5.000 cuentas por empresa.")
        for codigo, item in items.items():
            if len(codigo) > 2:
                padre = items.get(codigo[:-1])
                if padre is None:
                    raise ValueError(f"Falta la cuenta superior {codigo[:-1]} para {codigo}.")
                if padre["imputable"]:
                    raise ValueError(f"La cuenta superior {codigo[:-1]} debe ser de agrupación.")
                if item["activa"] and not padre["activa"]:
                    raise ValueError(f"La cuenta superior {codigo[:-1]} está inactiva.")
            if codigo in usados and (not item["activa"] or not item["imputable"]):
                raise CuentaConflictError(f"La cuenta {codigo} está asignada a comprobantes; conserva su estado imputable y activo.")

    def guardar(self, empresa_id, cuentas, editar=False):
        self._empresa(empresa_id, escribir=True)
        actual = self._catalogo(empresa_id)
        items = {k: cuenta_dict(v) for k, v in actual.items()}
        claves = set()
        for datos in cuentas:
            item = datos.model_dump()
            codigo = item["codigo"]
            if codigo in claves:
                raise ValueError(f"Código duplicado en el lote: {codigo}.")
            claves.add(codigo)
            if editar and codigo not in actual:
                raise LookupError("No se encontró la cuenta contable.")
            if not editar and codigo in actual:
                raise CuentaConflictError(f"La cuenta {codigo} ya existe. No se modificó el catálogo.")
            items[codigo] = item
        usados = set(self.db.scalars(select(ClasificacionContable.cuenta_codigo).where(
            ClasificacionContable.empresa_id == empresa_id).distinct()))
        self._validar_catalogo(items, usados)
        try:
            for codigo in claves:
                item = items[codigo]
                if editar:
                    row = actual[codigo]
                    for attr in ("nombre", "activa", "imputable"):
                        setattr(row, attr, item[attr])
                else:
                    self.db.add(CuentaContable(empresa_id=empresa_id, **item))
            self.db.commit()
        except IntegrityError as exc:
            self.db.rollback()
            raise CuentaConflictError("No se guardaron las cuentas. Actualiza el catálogo e inténtalo nuevamente.") from exc
        return self.listar(empresa_id)

    def eliminar(self, empresa_id, datos):
        self._empresa(empresa_id, escribir=True)
        try:
            actual = self._catalogo(empresa_id)
            codigo = datos.codigo
            cuenta = actual.get(codigo)
            if cuenta is None:
                raise LookupError("No se encontró la cuenta contable.")
            if cuenta_dict(cuenta) != datos.model_dump():
                raise CuentaConflictError("La cuenta cambió. Actualiza el listado antes de eliminarla.")
            if any(k != codigo and k.startswith(codigo) for k in actual):
                raise CuentaConflictError("La cuenta tiene subcuentas. Elimina primero las subcuentas que no estén en uso.")
            if self.db.scalar(select(ClasificacionContable.cuenta_codigo).where(
                    ClasificacionContable.empresa_id == empresa_id,
                    ClasificacionContable.cuenta_codigo == codigo).limit(1)) is not None:
                raise CuentaConflictError("La cuenta está asignada a comprobantes y no se puede eliminar.")
            if self.db.scalar(select(LineaAsiento.cuenta_codigo).join(AsientoContable).where(
                    AsientoContable.empresa_id == empresa_id,
                    LineaAsiento.cuenta_codigo == codigo).limit(1)) is not None:
                raise CuentaConflictError("La cuenta tiene movimientos en el Libro Diario y no se puede eliminar.")
            if self.db.scalar(select(MovimientoCartera.id).join(AsientoContable).where(
                    AsientoContable.empresa_id == empresa_id,
                    or_(MovimientoCartera.cuenta_efectivo == codigo,
                        MovimientoCartera.cuenta_comercial == codigo)).limit(1)) is not None:
                raise CuentaConflictError("La cuenta tiene cobros o pagos registrados y no se puede eliminar.")
            self.db.delete(cuenta)
            self.db.commit()
        except IntegrityError as exc:
            self.db.rollback()
            raise CuentaConflictError("La cuenta está en uso y no se eliminó.") from exc
        except Exception:
            self.db.rollback()
            raise
        return self.listar(empresa_id)

    def _depuracion(self, empresa_id, actual):
        """Determina el uso real en todos los períodos, sin limitar la consulta."""
        clasif = select(ClasificacionContable.cuenta_codigo).where(
            ClasificacionContable.empresa_id == empresa_id)
        diario = select(LineaAsiento.cuenta_codigo).join(AsientoContable).where(
            AsientoContable.empresa_id == empresa_id)
        efectivo = select(MovimientoCartera.cuenta_efectivo).join(AsientoContable).where(
            AsientoContable.empresa_id == empresa_id)
        comercial = select(MovimientoCartera.cuenta_comercial).join(AsientoContable).where(
            AsientoContable.empresa_id == empresa_id)
        motivos = {}
        for consulta, origen in ((clasif, "Clasificación"), (diario, "Libro Diario"),
                                  (efectivo, "Cobros y pagos"), (comercial, "Cobros y pagos")):
            for codigo in self.db.scalars(consulta.distinct()):
                if codigo:
                    motivos.setdefault(codigo, set()).add(origen)
        for codigo in tuple(motivos):
            for n in range(2, len(codigo)):
                padre = codigo[:n]
                if padre in actual:
                    motivos.setdefault(padre, set()).add("Agrupación de cuenta en uso")
        return {
            "empresa_id": empresa_id,
            "libres": [cuenta_dict(c) for k, c in actual.items() if k not in motivos],
            "protegidas": [dict(codigo=k, nombre=c.nombre, motivos=sorted(motivos[k]))
                           for k, c in actual.items() if k in motivos],
        }

    def previsualizar_depuracion(self, empresa_id):
        self._empresa(empresa_id)
        return self._depuracion(empresa_id, self._catalogo(empresa_id))

    def depurar(self, empresa_id, cuentas):
        """Elimina exclusivamente el conjunto de cuentas libres confirmado."""
        self._empresa(empresa_id, escribir=True)
        try:
            actual = self._catalogo(empresa_id)
            estado = self._depuracion(empresa_id, actual)
            esperado = sorted((c.model_dump() for c in cuentas), key=lambda c: c["codigo"])
            if esperado != estado["libres"]:
                raise CuentaConflictError("Las cuentas libres cambiaron. Vuelve a revisar la limpieza antes de confirmar.")
            for c in estado["libres"]:
                self.db.delete(actual[c["codigo"]])
            self.db.commit()
        except IntegrityError as exc:
            self.db.rollback()
            raise CuentaConflictError("Una cuenta está en uso. No se eliminó ninguna cuenta.") from exc
        except Exception:
            self.db.rollback()
            raise
        return {"empresa_id": empresa_id, "eliminadas": len(estado["libres"]),
                "protegidas": estado["protegidas"], "cuentas": self.listar(empresa_id)}

    def comprobantes_asignados(self, empresa_id, codigo=None, origen=None, pagina=1, por_pagina=100):
        """Una fila por referencia de una cuenta, incluyendo SIRE sin importar."""
        self._empresa(empresa_id)
        c, a, l, m, d = ClasificacionContable, AsientoContable, LineaAsiento, MovimientoCartera, Comprobante
        compras_ventas = case((c.libro == "rce", "COMPRA"), else_="VENTA")
        clasificaciones = select(
            c.periodo.label("periodo"), compras_ventas.label("operacion"), c.tipo.label("tipo"),
            c.serie.label("serie"), c.numero.label("numero"), c.tipo_documento.label("tipo_documento"),
            c.contraparte.label("contraparte"), literal("").label("razon_social"),
            c.cuenta_codigo.label("cuenta"), literal("CLASIFICACION").label("origen"),
            literal("").label("referencia"), literal(0).label("orden"),
        ).where(c.empresa_id == empresa_id)

        campos_asiento = (a.periodo.label("periodo"), a.tipo_operacion.label("operacion"),
                          d.tipo_comprobante.label("tipo"), d.serie.label("serie"), d.numero.label("numero"),
                          d.tipo_documento_contraparte.label("tipo_documento"),
                          d.numero_documento_contraparte.label("contraparte"),
                          d.razon_social_contraparte.label("razon_social"))
        doc_join = and_(d.id == a.comprobante_id, d.empresa_id == a.empresa_id)
        diario = select(*campos_asiento, l.cuenta_codigo.label("cuenta"), literal("DIARIO").label("origen"),
                        cast(a.id, String(20)).label("referencia"), l.orden.label("orden")
                        ).select_from(l).join(a, a.id == l.asiento_id).join(d, doc_join).where(a.empresa_id == empresa_id)

        def cartera(cuenta, orden):
            return select(*campos_asiento, cuenta.label("cuenta"), literal("CARTERA").label("origen"),
                          cast(m.id, String(20)).label("referencia"), literal(orden).label("orden")
                          ).select_from(m).join(a, a.id == m.asiento_origen_id).join(d, doc_join).where(a.empresa_id == empresa_id)

        referencias = union_all(clasificaciones, diario, cartera(m.cuenta_efectivo, 1),
                                 cartera(m.cuenta_comercial, 2)).subquery()
        q = select(referencias)
        if codigo:
            # Una agrupadora muestra también el motivo de protección de sus descendientes.
            q = q.where(referencias.c.cuenta.startswith(codigo))
        if origen:
            q = q.where(referencias.c.origen == origen)
        total = self.db.scalar(select(func.count()).select_from(q.subquery()))
        filas = [dict(r) for r in self.db.execute(q.order_by(
            referencias.c.periodo.desc(), referencias.c.operacion, referencias.c.tipo,
            referencias.c.serie, referencias.c.numero, referencias.c.tipo_documento,
            referencias.c.contraparte, referencias.c.cuenta, referencias.c.origen,
            referencias.c.referencia, referencias.c.orden,
        ).offset((pagina - 1)*por_pagina).limit(por_pagina)).mappings()]
        # Solo enriquecer las clasificaciones cuando existe coincidencia inequívoca
        # en la empresa, el período y la identidad contable. No inventar clientes.
        hash_por_indice = {i: huella_clave(clave_comprobante(
            r["operacion"], r["tipo"], r["serie"], r["numero"], r["contraparte"]))
            for i, r in enumerate(filas) if r["origen"] == "CLASIFICACION"}
        locales = {}
        if hash_por_indice:
            locales = {r.identidad: r for r in self.db.scalars(select(d).where(
                d.empresa_id == empresa_id, d.identidad.in_(set(hash_por_indice.values()))))}
        for i, huella in hash_por_indice.items():
            fila, local = filas[i], locales.get(huella)
            if local is not None and local.periodo_tributario == fila["periodo"]:
                try:
                    libro = "rce" if fila["operacion"] == "COMPRA" else "rvie"
                    identidad = identidad_documento(libro, dict(tipo=local.tipo_comprobante,
                        serie=local.serie, numero=local.numero, tipo_documento=local.tipo_documento_contraparte,
                        contraparte=local.numero_documento_contraparte))
                    if identidad == tuple(fila[k] for k in ("tipo", "serie", "numero", "tipo_documento", "contraparte")):
                        fila.update(contraparte=local.numero_documento_contraparte, razon_social=local.razon_social_contraparte)
                except ValueError:
                    pass
        return {"empresa_id": empresa_id, "pagina": pagina, "por_pagina": por_pagina, "total": total, "filas": filas}

    def vaciar(self, empresa_id, cuentas):
        """Vacía solo un catálogo expresamente confirmado, sin actividad contable."""
        self._empresa(empresa_id, escribir=True)
        try:
            actual = self._catalogo(empresa_id)
            esperado = [c.model_dump() for c in cuentas]
            if sorted(esperado, key=lambda c: c["codigo"]) != [cuenta_dict(c) for c in actual.values()]:
                raise CuentaConflictError("El plan cambió desde la última consulta. Actualiza y revisa antes de vaciarlo.")
            if self.db.scalar(select(ClasificacionContable.cuenta_codigo).where(
                    ClasificacionContable.empresa_id == empresa_id).limit(1)) is not None:
                raise CuentaConflictError("No se puede vaciar el plan: existen comprobantes con cuentas asignadas. No se eliminó ninguna cuenta.")
            if self.db.scalar(select(AsientoContable.id).where(
                    AsientoContable.empresa_id == empresa_id).limit(1)) is not None:
                raise CuentaConflictError("No se puede vaciar el plan: existen asientos en el Libro Diario. No se eliminó ninguna cuenta.")
            for cuenta in actual.values():
                self.db.delete(cuenta)
            self.db.commit()
        except IntegrityError as exc:
            self.db.rollback()
            raise CuentaConflictError("El plan está en uso. No se eliminó ninguna cuenta.") from exc
        except Exception:
            self.db.rollback()
            raise
        return self.listar(empresa_id)

    def clasificaciones(self, empresa_id, libro, periodo):
        e = self._empresa(empresa_id)
        q = select(ClasificacionContable).where(
            ClasificacionContable.empresa_id == empresa_id,
            ClasificacionContable.libro == libro, ClasificacionContable.periodo == periodo,
        ).limit(MAX_DOCUMENTOS + 1)
        rows = list(self.db.scalars(q))
        if len(rows) > MAX_DOCUMENTOS:
            raise ValueError("El período contiene demasiadas clasificaciones para esta vista.")
        return {"ruc": e.ruc, "libro": libro, "periodo": periodo,
                "cuentas": self.listar(empresa_id),
                "clasificaciones": [
                    {"tipo": r.tipo, "serie": r.serie, "numero": r.numero,
                     "tipo_documento": r.tipo_documento, "contraparte": r.contraparte,
                     "cuenta": r.cuenta_codigo}
                    for r in rows]}

    def asignar(self, empresa_id, libro, periodo, datos):
        self._empresa(empresa_id, escribir=True)
        keys = [identidad_documento(libro, d.model_dump()) for d in datos.documentos]
        if len(keys) != len(set(keys)):
            raise ValueError("Hay identidades repetidas en la selección.")
        if datos.cuenta is not None:
            cuenta = self.db.get(CuentaContable, (empresa_id, datos.cuenta))
            if cuenta is None or not cuenta.activa or not cuenta.imputable:
                raise ValueError("Selecciona una cuenta activa e imputable del plan de esta empresa.")
        actuales = {key: self.db.get(ClasificacionContable, (empresa_id, libro, periodo, *key)) for key in keys}
        cambios = [key for key, row in actuales.items() if (row.cuenta_codigo if row else None) != datos.cuenta]
        if cambios:
            contabilizados = self.db.scalar(select(AsientoContable.id).where(
                AsientoContable.empresa_id == empresa_id, AsientoContable.periodo == periodo,
                AsientoContable.tipo_operacion == ("VENTA" if libro == "rvie" else "COMPRA"),
                AsientoContable.identidad_clasificacion.in_([huella_json(key) for key in cambios]),
            ).limit(1))
            if contabilizados is not None:
                raise CuentaConflictError("La selección contiene comprobantes con asiento registrado. No se modificó su clasificación.")
        if datos.cuenta is not None:
            cantidad = self.db.scalar(select(func.count()).select_from(ClasificacionContable).where(
                ClasificacionContable.empresa_id == empresa_id, ClasificacionContable.libro == libro,
                ClasificacionContable.periodo == periodo))
            if cantidad + sum(row is None for row in actuales.values()) > MAX_DOCUMENTOS:
                raise ValueError("El período supera el límite de clasificaciones.")
        try:
            for key, row in actuales.items():
                if datos.cuenta is None:
                    if row is not None:
                        self.db.delete(row)
                elif row is None:
                    tipo, serie, numero, td, doc = key
                    self.db.add(ClasificacionContable(
                        empresa_id=empresa_id, libro=libro, periodo=periodo, tipo=tipo, serie=serie,
                        numero=numero, tipo_documento=td, contraparte=doc, cuenta_codigo=datos.cuenta,
                    ))
                else:
                    row.cuenta_codigo = datos.cuenta
                    row.fecha_actualizacion = datetime.now(timezone.utc).replace(tzinfo=None)
            self.db.commit()
        except IntegrityError as exc:
            self.db.rollback()
            raise CuentaConflictError("No se guardó la clasificación. Actualiza las cuentas.") from exc
        return self.clasificaciones(empresa_id, libro, periodo)

    def comprobantes_locales(self, empresa_id, libro, periodo):
        """No importa ni cambia comprobantes; consulta un período ya asignado."""
        e = self._empresa(empresa_id)
        q = select(Comprobante).where(
            Comprobante.empresa_id == empresa_id, Comprobante.periodo_tributario == periodo,
            Comprobante.tipo_operacion == ("VENTA" if libro == "rvie" else "COMPRA"),
        ).order_by(Comprobante.fecha_emision, Comprobante.id).limit(MAX_DOCUMENTOS + 1)
        rows = list(self.db.scalars(q))
        if len(rows) > MAX_DOCUMENTOS:
            raise ValueError("El período supera el límite de comprobantes de esta vista.")
        asientos = dict(self.db.execute(select(AsientoContable.comprobante_id, AsientoContable.id).where(
            AsientoContable.empresa_id == empresa_id, AsientoContable.periodo == periodo,
            AsientoContable.tipo_operacion == ("VENTA" if libro == "rvie" else "COMPRA"),
        )).all())
        return {"ruc": e.ruc, "libro": libro, "periodo": periodo, "documentos": [
            {"car": (r.fuente_sire or {}).get("car", ""), "fecha_emision": r.fecha_emision.isoformat(), "tipo": r.tipo_comprobante,
             "serie": r.serie, "numero": r.numero, "numero_final": "",
             "tipo_documento": r.tipo_documento_contraparte or "", "contraparte": r.numero_documento_contraparte,
             "razon_social": r.razon_social_contraparte, "moneda": r.codigo_moneda,
             "base": str(r.base_gravada), "igv": str(r.igv), "total": str(r.importe_total),
             "cuenta_contable": "", "observaciones": (["Origen: SIRE · " + (r.fuente_sire or {}).get("origen", "")] if r.origen == "SIRE" else [])
             + ([f"Asiento local #{asientos[r.id]} registrado"] if r.id in asientos else [])}
            for r in rows]}
