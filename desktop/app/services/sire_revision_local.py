"""Borradores e historial del escritorio; nunca autorizan envíos tributarios."""
from collections import Counter, deque
from datetime import datetime, timezone
import json
import os
import tempfile
from pathlib import Path
import re

ESTADOS = ("COINCIDE", "DIFERENTE", "SOLO_SUNAT", "SOLO_LOCAL", "REVISAR")
DECISIONES = ("ACEPTAR", "COMPLEMENTAR", "REEMPLAZAR")
MAX_BORRADOR = 64 * 1024 * 1024
MAX_FILAS = 120000


def leer_borrador(path, empresa, empresa_id, libro, periodo):
    """Valida la identidad contra el backend y restaura una instantánea v1.
    Recalcula conteos; nunca restaura una autorización de envío.
    """
    with open(path, "rb") as file:
        raw = file.read(MAX_BORRADOR + 1)
    if len(raw) > MAX_BORRADOR:
        raise ValueError("El borrador supera 64 MB.")
    try:
        data = json.loads(raw)
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise ValueError("El archivo no es un borrador JSON válido.") from exc
    if not isinstance(data, dict) or data.get("version") != 1 or data.get("estado") != "BORRADOR_NO_ENVIADO":
        raise ValueError("Solo se admiten borradores locales v1 no enviados.")
    if (not isinstance(empresa, dict) or empresa.get("id") != empresa_id or empresa.get("activo") is not True
            or data.get("empresa_id") != empresa_id or data.get("ruc") != empresa.get("ruc")
            or data.get("libro") != libro or data.get("periodo") != periodo):
        raise ValueError("El borrador no corresponde a la empresa activa, libro o período seleccionado.")
    if data.get("decision") not in DECISIONES:
        raise ValueError("La decisión guardada no es reconocida.")
    fecha = data.get("fecha_revision_utc")
    fecha_comparacion = data.get("fecha_comparacion_utc", fecha)
    try:
        for value in (fecha, fecha_comparacion):
            parsed = datetime.fromisoformat(value)
            if parsed.tzinfo is None:
                raise ValueError()
    except (ValueError, TypeError) as exc:
        raise ValueError("Fecha de revisión del borrador inválida.") from exc
    filas = data.get("comparacion")
    if not isinstance(filas, list) or len(filas) > MAX_FILAS:
        raise ValueError("La comparación guardada no tiene un formato válido.")
    counts = Counter()
    total_sunat = total_local = 0
    for fila in filas:
        if not isinstance(fila, dict) or fila.get("estado") not in ESTADOS:
            raise ValueError("Estado de comparación no reconocido.")
        s, l, motivos = fila.get("sunat"), fila.get("local"), fila.get("motivos")
        if (not isinstance(s, list) or not isinstance(l, list) or not (s or l)
                or not isinstance(motivos, list) or any(not isinstance(m, str) for m in motivos)):
            raise ValueError("Fila de comparación inválida.")
        if (fila["estado"] == "SOLO_LOCAL" and (s or len(l) != 1)
                or fila["estado"] == "SOLO_SUNAT" and (l or len(s) != 1)
                or fila["estado"] in ("COINCIDE", "DIFERENTE") and (len(s) != 1 or len(l) != 1)):
            raise ValueError("El estado no coincide con los documentos de la fila.")
        for doc in s + l:
            if not isinstance(doc, dict) or any(not isinstance(doc.get(k), str) for k in
                    ("tipo", "serie", "numero", "contraparte", "fecha_emision", "moneda")):
                raise ValueError("Documento guardado no reconocido.")
            if any(doc.get(k) is not None and not isinstance(doc[k], str) for k in ("base", "igv", "total")):
                raise ValueError("Importes guardados inválidos.")
        counts[fila["estado"]] += 1
        total_sunat += len(s)
        total_local += len(l)
        if total_sunat > 20000 or total_local > 100000:
            raise ValueError("El borrador supera el límite de comprobantes.")
    fuente, criterio = data.get("fuente"), data.get("criterio_local")
    if not isinstance(fuente, str) or not isinstance(criterio, str) or len(fuente)>4000 or len(criterio)>4000:
        raise ValueError("Datos de origen del borrador inválidos.")
    return {
        "comparacion": {"empresa_id": empresa_id, "ruc": empresa["ruc"], "libro": libro,
                        "periodo": periodo, "filas": filas, "conteos": {e: counts[e] for e in ESTADOS},
                        "total_sunat": total_sunat, "total_local": total_local,
                        "criterio_local": criterio, "fecha_comparacion_utc": fecha_comparacion},
        "decision": data["decision"], "fecha_revision_utc": fecha, "fuente": fuente,
    }


def guardar_borrador(path, data):
    """Guarda de forma atómica para no dejar un borrador incompleto."""
    payload = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False).encode("utf-8")
    if len(payload) > MAX_BORRADOR:
        raise ValueError("El borrador supera 64 MB y no se puede recuperar en esta versión.")
    path = Path(path)
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".sire-", suffix=".tmp", delete=False) as file:
            temp = Path(file.name)
            file.write(payload)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temp, path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def ruta_historial(root, empresa_id, libro, periodo):
    if type(empresa_id) is not int or empresa_id <= 0 or libro not in ("rvie", "rce") or not re.fullmatch(r"[0-9]{6}", periodo):
        raise ValueError("Contexto de historial inválido.")
    return Path(root) / "sire" / f"{empresa_id}_{libro}_{periodo}.jsonl"


def anotar_historial(path, accion, resultado, ticket=None, decision=None):
    """Bitácora local de consultas y borradores. No registra tokens/documentos."""
    event = {"fecha_utc": datetime.now(timezone.utc).isoformat(), "accion": accion,
             "resultado": resultado, "ticket": ticket if isinstance(ticket, str) and re.fullmatch(r"[0-9]{10,20}", ticket) else None,
             "decision": decision if decision in DECISIONES else None}
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as file:
        file.write(json.dumps(event, ensure_ascii=False) + "\n")


def leer_historial(path):
    rows = deque(maxlen=200)
    path = Path(path)
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as file:
        for line in file:
            try:
                event = json.loads(line)
                if isinstance(event, dict) and all(isinstance(event.get(k), str) for k in ("fecha_utc", "accion", "resultado")):
                    rows.append(event)
            except (ValueError, RecursionError):
                continue
    return list(reversed(rows))


def verificar_preparacion(comparacion, decision, recuperado=False):
    """Lista de pendientes de revisión; no es una validación tributaria."""
    if decision not in DECISIONES:
        raise ValueError("Selecciona una decisión de trabajo.")
    counts = Counter(f["estado"] for f in comparacion["filas"])
    pendientes = []
    if recuperado:
        pendientes.append("La comparación proviene de un borrador: actualizarla desde SUNAT y MySQL.")
    if counts["DIFERENTE"] or counts["REVISAR"]:
        pendientes.append(f"Resolver {counts['DIFERENTE']} diferencias y {counts['REVISAR']} filas de revisión manual.")
    if counts["SOLO_SUNAT"] or counts["SOLO_LOCAL"]:
        pendientes.append(f"Revisar {counts['SOLO_SUNAT']} filas solo SUNAT y {counts['SOLO_LOCAL']} solo Syscontable.")
    pendientes.append("Confirmar la propuesta completa, sin filtros, y que el período sigue sin presentar.")
    if decision != "ACEPTAR":
        pendientes.append("Verificar la asignación explícita de cada candidato y completar los campos faltantes del anexo de carga aplicable.")
        pendientes.append("Preparar el ZIP desde Operaciones MySQL y verificar el perfil tributario. Validar externamente el archivo antes de habilitar TUS.")
    pendientes.append("Validar la operación oficial y su resultado en SUNAT antes de habilitar envíos.")
    return pendientes


def exportar_revision_csv(path, comparacion, decision):
    """CSV editable de preparación; deliberadamente NO es un anexo SUNAT.

    Incluye candidatos pendientes con su motivo. No presume que un documento
    sea elegible para complemento ni que representen la totalidad del libro.
    """
    import csv
    if decision not in ("COMPLEMENTAR", "REEMPLAZAR"):
        raise ValueError("Selecciona complementar o reemplazar.")
    campos = ("id", "tipo", "serie", "numero", "tipo_documento", "contraparte",
              "razon_social", "fecha_emision", "fecha_vencimiento", "periodo_tributario",
              "moneda", "tipo_cambio", "base", "base_exonerada", "base_inafecta", "igv",
              "isc", "otros_tributos", "otros_cargos", "total", "tipo_comprobante_modificado",
              "serie_modificada", "numero_modificado", "fecha_emision_modificada", "estado")
    filas = []
    for fila in comparacion["filas"]:
        if decision == "COMPLEMENTAR" and fila["estado"] != "SOLO_LOCAL":
            continue
        for doc in fila["local"]:
            motivo = "Revisar datos del anexo y elegibilidad"
            if doc.get("periodo_tributario") != comparacion["periodo"]:
                motivo = "Período pendiente o distinto; no habilitado para carga"
            elif fila["estado"] == "REVISAR":
                motivo = "Identidad o datos ambiguos; revisión manual"
            filas.append({
                "ruc": comparacion["ruc"], "libro": comparacion["libro"],
                "periodo_objetivo": comparacion["periodo"], "decision": decision,
                "resultado_comparacion": fila["estado"], "pendiente": motivo,
                **{k: doc.get(k) for k in campos},
            })
    if not filas:
        raise ValueError("No hay candidatos locales para la decisión seleccionada.")
    # Evitar ejecución de fórmulas en hojas de cálculo para texto libre;
    # conservar los importes negativos como números.
    text_fields = {"serie", "numero", "contraparte", "razon_social", "serie_modificada", "numero_modificado"}
    for fila in filas:
        for key in text_fields:
            val = fila.get(key)
            if isinstance(val, str) and val.lstrip().startswith(("=", "+", "-", "@")):
                fila[key] = "'" + val
    path = Path(path)
    temp = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8-sig", newline="", dir=path.parent,
                                         prefix=".sire-", suffix=".tmp", delete=False) as file:
            temp = Path(file.name)
            writer = csv.DictWriter(file, fieldnames=("ruc", "libro", "periodo_objetivo", "decision",
                "resultado_comparacion", "pendiente", *campos))
            writer.writeheader()
            writer.writerows(filas)
        os.replace(temp, path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
    return len(filas)
