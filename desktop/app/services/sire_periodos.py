"""Normalización de ejercicios y períodos informados por SIRE (solo lectura)."""
from dataclasses import dataclass
import re
import unicodedata


MESES = (
    "Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio",
    "Julio", "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre",
)
PRESENTADO = "PRESENTADO"
NO_PRESENTADO = "NO_PRESENTADO"
OTRO = "OTRO"


def _texto(dato):
    if isinstance(dato, (str, int)) and not isinstance(dato, bool):
        return str(dato).strip()
    return ""


def _campo(datos, *nombres):
    for nombre in nombres:
        valor = _texto(datos.get(nombre))
        if valor:
            return valor
    return ""


def categoria_estado(estado):
    texto = unicodedata.normalize("NFKD", estado)
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    texto = " ".join(texto.casefold().split())
    if texto == "presentado":
        return PRESENTADO
    if texto == "no presentado":
        return NO_PRESENTADO
    return OTRO


def _anio(valor):
    texto = _texto(valor)
    return texto if re.fullmatch(r"[1-9][0-9]{3}", texto) else ""


def _codigo_periodo(datos):
    valor = _campo(datos, "perTributario", "periodo", "periodoTributario")
    # Acepta AAAAMM y AAAA-MM. No se inventan meses ni ejercicios.
    match = re.fullmatch(r"([1-9][0-9]{3})-?(0[1-9]|1[0-2])", valor)
    return "".join(match.groups()) if match else ""


@dataclass(frozen=True)
class PeriodoSire:
    codigo: str
    codigo_estado: str
    estado: str
    observacion: str = ""

    @property
    def mes(self):
        return MESES[int(self.codigo[4:]) - 1]

    @property
    def categoria(self):
        return categoria_estado(self.estado)


@dataclass(frozen=True)
class EjercicioSire:
    anio: str
    estado: str
    periodos: tuple[PeriodoSire, ...]

    def cantidad(self, categoria):
        return sum(p.categoria == categoria for p in self.periodos)


@dataclass(frozen=True)
class ConsultaPeriodosSire:
    ejercicios: tuple[EjercicioSire, ...]
    omitidos: int = 0
    repetidos: int = 0
    conflictos: int = 0


def normalizar_periodos_sire(respuesta):
    """Admite lista de ejercicios, un ejercicio, envoltorio o períodos planos.

    Conserva descripciones de SUNAT, diferencia el estado anual del mensual
    y nunca rellena períodos faltantes. Los duplicados no inflan los conteos.
    """
    if isinstance(respuesta, list):
        registros = respuesta
    elif isinstance(respuesta, dict):
        if any(k in respuesta for k in ("numEjercicio", "ejercicio", "perTributario", "periodo", "periodoTributario")):
            registros = [respuesta]
        else:
            contenedor = next(
                (respuesta[k] for k in ("lisEjercicios", "ejercicios", "lisPeriodos", "periodos") if k in respuesta),
                None,
            )
            if not isinstance(contenedor, list):
                raise ValueError("SUNAT devolvió una estructura de períodos no reconocida.")
            registros = contenedor
    else:
        raise ValueError("SUNAT devolvió una estructura de períodos no reconocida.")

    ejercicios = {}
    omitidos = repetidos = conflictos = 0

    def ejercicio(anio):
        return ejercicios.setdefault(anio, {"estado": "", "periodos": {}})

    def agregar_periodo(datos, anio_esperado=""):
        nonlocal omitidos, repetidos, conflictos
        if not isinstance(datos, dict):
            omitidos += 1
            return
        codigo = _codigo_periodo(datos)
        if not codigo or (anio_esperado and codigo[:4] != anio_esperado):
            omitidos += 1
            return
        detalle = PeriodoSire(
            codigo,
            _campo(datos, "codEstado", "codigoEstado"),
            _campo(datos, "desEstado", "estado", "descripcionEstado") or "Sin descripción",
        )
        periodos = ejercicio(codigo[:4])["periodos"]
        anterior = periodos.get(codigo)
        if anterior is None:
            periodos[codigo] = detalle
        else:
            repetidos += 1
            if anterior.observacion:
                return
            if (anterior.codigo_estado, anterior.estado) != (detalle.codigo_estado, detalle.estado):
                conflictos += 1
                periodos[codigo] = PeriodoSire(
                    codigo, "", "Estados contradictorios",
                    f"SUNAT devolvió: {anterior.estado} ({anterior.codigo_estado or 'sin código'}) y "
                    f"{detalle.estado} ({detalle.codigo_estado or 'sin código'}).",
                )

    for registro in registros:
        if not isinstance(registro, dict):
            omitidos += 1
            continue
        anio = _anio(_campo(registro, "numEjercicio", "ejercicio"))
        mensual = any(k in registro for k in ("perTributario", "periodo", "periodoTributario"))
        detalle = next((registro[k] for k in ("lisPeriodos", "periodos") if k in registro), None)
        tiene_lista = any(k in registro for k in ("lisPeriodos", "periodos"))
        if mensual:
            agregar_periodo(registro, anio)
        elif anio or tiene_lista:
            if anio:
                anual = ejercicio(anio)
                estado = _campo(registro, "desEstado", "estado", "descripcionEstado")
                if estado:
                    if anual["estado"] and anual["estado"] != estado:
                        anual["estado"] = "Estados contradictorios"
                        conflictos += 1
                    else:
                        anual["estado"] = estado
            if tiene_lista:
                if isinstance(detalle, list):
                    for periodo in detalle:
                        agregar_periodo(periodo, anio)
                else:
                    omitidos += 1
            elif not anio:
                omitidos += 1
        else:
            omitidos += 1
    return ConsultaPeriodosSire(
        tuple(
            EjercicioSire(anio, datos["estado"], tuple(
                datos["periodos"][codigo] for codigo in sorted(datos["periodos"], reverse=True)
            ))
            for anio, datos in sorted(ejercicios.items(), reverse=True)
        ),
        omitidos, repetidos, conflictos,
    )
