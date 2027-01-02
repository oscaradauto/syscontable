"""Laboratorio aislado: una autenticación y, opcionalmente, una descarga candidata.

No es una integración oficial documentada de consultacpe. El scope api-cpe se
publica para GRE; el contrato candidato de descarga se ha descrito en fuentes
técnicas externas. No modifica permisos, no usa sesiones/cookies del portal y
no guarda datos. Un error de autorización detiene la prueba.
"""
import argparse
import base64
from datetime import date
import errno
from getpass import getpass, GetPassWarning
from http.client import RemoteDisconnected
from io import BytesIO
import json
import re
import socket
import ssl
from uuid import UUID
import warnings
from zipfile import ZipFile, is_zipfile

import requests
from urllib3.exceptions import ReadTimeoutError

from desktop.app.services.sire_conceptos import MAX_XML, leer_comprobante_xml

TOKEN_BASE = "https://api-seguridad.sunat.gob.pe/v1/clientessol"
SCOPE = "https://api-cpe.sunat.gob.pe"
RUTA = SCOPE + "/v1/contribuyente/consultacpe/comprobantes"
RECURSO = "/v1/contribuyente/consultacpe"
MAX_TOKEN_RESP = 128 * 1024
MAX_RESP = 16 * 1024 * 1024
MAX_ARCHIVO = 10 * 1024 * 1024


class ErrorDiagnostico(ValueError):
    """Mensaje fijo, seguro para mostrar sin revelar la respuesta."""


def clasificar_error_red(error):
    """Clasifica por tipos y códigos, sin mostrar mensajes, URLs ni secretos."""
    pendientes = [error]
    revisados = set()
    causas = []
    while pendientes:
        causa = pendientes.pop()
        if not isinstance(causa, BaseException) or id(causa) in revisados:
            continue
        revisados.add(id(causa))
        causas.append(causa)
        pendientes.extend((causa.__cause__, causa.__context__,
                           getattr(causa, "reason", None), *causa.args))

    def tiene(tipo):
        return any(isinstance(causa, tipo) for causa in causas)

    codigos = {getattr(causa, campo, None) for causa in causas
               for campo in ("errno", "winerror")}
    if tiene(requests.exceptions.ProxyError):
        return "PROXY_ERROR (fallo de conexión con proxy)"
    if tiene((requests.exceptions.SSLError, ssl.SSLError)):
        return "TLS_ERROR (fallo de TLS o certificado)"
    if tiene(socket.gaierror):
        return "DNS_ERROR (no se pudo resolver el host)"
    if tiene(RemoteDisconnected):
        return "REMOTE_DISCONNECTED (conexión cerrada sin respuesta HTTP)"
    if tiene(ConnectionResetError) or codigos & {errno.ECONNRESET, 10054}:
        return "CONNECTION_RESET (conexión interrumpida)"
    if tiene(ConnectionRefusedError) or codigos & {errno.ECONNREFUSED, 10061}:
        return "CONNECTION_REFUSED (conexión rechazada)"
    if tiene(requests.exceptions.ConnectTimeout):
        return "CONNECT_TIMEOUT (tiempo de conexión agotado)"
    if tiene((requests.exceptions.ReadTimeout, ReadTimeoutError)):
        return "READ_TIMEOUT (tiempo de lectura agotado)"
    if tiene((requests.exceptions.Timeout, TimeoutError)):
        return "TIMEOUT (tiempo de espera agotado)"
    if tiene(requests.exceptions.ChunkedEncodingError):
        return "RESPUESTA_INCOMPLETA"
    return "CONNECTION_ERROR (causa específica no identificada)"


def diagnosticar_red():
    """Una única petición pública a la raíz, sin credenciales ni documentos."""
    print("Diagnóstico de conectividad pública: api-cpe.sunat.gob.pe")
    print("Un HEAD sin credenciales, proxy de entorno ni redirecciones; TLS verificado.")
    with requests.Session() as sesion:
        sesion.trust_env = False
        with sesion.head(SCOPE + "/", timeout=(10, 20),
                         allow_redirects=False, verify=True, stream=True) as respuesta:
            print("HTTP conectividad:", respuesta.status_code)
            print("Se recibió una respuesta HTTP del host.")
            print("Esto no confirma la ruta candidata ni autorización de descarga.")
    return 0


def leer_json(respuesta, limite):
    tipo = respuesta.headers.get("Content-Type", "").split(";", 1)[0].lower().strip()
    if tipo != "application/json" and not tipo.endswith("+json"):
        raise ErrorDiagnostico("Respuesta no declarada como JSON.")
    cuerpo = bytearray()
    for parte in respuesta.iter_content(chunk_size=8192):
        if len(cuerpo) + len(parte) > limite:
            raise ErrorDiagnostico("Respuesta demasiado grande.")
        cuerpo.extend(parte)
    datos = json.loads(cuerpo)
    if not isinstance(datos, dict):
        raise ErrorDiagnostico("Respuesta JSON no reconocida.")
    return datos


def referencia_consultacpe(token):
    """Solo busca una referencia exacta localmente; no verifica firma ni permisos."""
    if not isinstance(token, str) or len(token) > 65536 or token.count(".") != 2:
        return False
    try:
        payload = token.split(".")[1]
        datos = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        valores = [datos]
        while valores:
            valor = valores.pop()
            if isinstance(valor, dict):
                valores.extend(valor.keys())
                valores.extend(valor.values())
            elif isinstance(valor, list):
                valores.extend(valor)
            elif isinstance(valor, str):
                if any(x in {"consultacpe", RECURSO, SCOPE + RECURSO} for x in valor.split()):
                    return True
    except (ValueError, UnicodeError, RecursionError):
        pass
    return False


def identidad_compra(emisor, tipo, serie, numero, fecha):
    if not re.fullmatch(r"[0-9]{11}", emisor) or tipo not in {"01", "03", "07", "08"}:
        raise ErrorDiagnostico("RUC emisor o tipo de CPE inválido.")
    serie = serie.strip().upper()
    if not re.fullmatch(r"[A-Z][A-Z0-9]{3}", serie) or not re.fullmatch(r"[0-9]{1,8}", numero) or int(numero) == 0:
        raise ErrorDiagnostico("Serie o número de CPE inválido.")
    fecha = date.fromisoformat(fecha).isoformat()
    return emisor, tipo, serie, str(int(numero)), fecha


def url_candidata(identidad):
    emisor, tipo, serie, numero, fecha = identidad
    emisor, tipo, serie, numero, _ = identidad_compra(emisor, tipo, serie, numero, fecha)
    # Código de origen y sufijo reportados para esta ruta en fuentes externas.
    # Nunca probar variantes automáticamente.
    return f"{RUTA}/{emisor}-{tipo}-{serie}-{numero}-2/02"


def comprobar_xml(datos, identidad, receptor):
    """Decodifica solo el archivo esperado y compara su identidad UBL.
    No muestra, extrae al disco ni asocia archivos ajenos.
    """
    datos_archivo = datos.get("data")
    codificado = datos.get("valArchivo")
    if codificado is None and isinstance(datos_archivo, dict):
        codificado = datos_archivo.get("valArchivo")
    if not isinstance(codificado, str) or len(codificado) > (MAX_ARCHIVO * 4 // 3 + 8):
        raise ErrorDiagnostico("No se recibió un archivo XML reconocido en valArchivo.")
    try:
        archivo = base64.b64decode(codificado, validate=True)
    except ValueError as exc:
        raise ErrorDiagnostico("Archivo base64 inválido.") from exc
    if not archivo or len(archivo) > MAX_ARCHIVO:
        raise ErrorDiagnostico("Archivo vacío o demasiado grande.")

    def originales():
        if is_zipfile(BytesIO(archivo)):
            with ZipFile(BytesIO(archivo)) as z:
                entradas = z.infolist()
                if len(entradas) > 100 or sum(i.file_size for i in entradas) > MAX_ARCHIVO:
                    raise ErrorDiagnostico("ZIP supera límites de seguridad.")
                for i in entradas:
                    if not i.is_dir() and i.filename.lower().endswith(".xml"):
                        if i.file_size > MAX_XML:
                            raise ErrorDiagnostico("XML demasiado grande.")
                        with z.open(i) as f:
                            yield f.read(MAX_XML + 1)
        else:
            yield archivo

    encontrados = []
    for original in originales():
        try:
            clave, ruc_receptor, tipo_receptor, concepto = leer_comprobante_xml(original)
        except ValueError:
            # El ZIP puede incluir un CDR, que no es una factura.
            continue
        if clave != identidad or ruc_receptor != receptor or tipo_receptor not in ("", "6"):
            # Nunca mostrar un XML de otra empresa o comprobante.
            raise ErrorDiagnostico("El XML recibido no corresponde al comprobante de la empresa.")
        encontrados.append(concepto)
    if len(encontrados) != 1:
        raise ErrorDiagnostico("No se identificó un único XML del comprobante esperado.")
    return encontrados[0]


def solicitar_token(ruc, usuario, client_id, clave, secreto):
    payload = dict(grant_type="password", scope=SCOPE, client_id=client_id,
                   client_secret=secreto, username=ruc + usuario, password=clave)
    try:
        with requests.Session() as sesion:
            sesion.trust_env = False
            with sesion.post(f"{TOKEN_BASE}/{client_id}/oauth2/token/", data=payload,
                             timeout=(10, 30), allow_redirects=False, verify=True, stream=True) as respuesta:
                print("HTTP autenticación:", respuesta.status_code)
                if respuesta.status_code != 200:
                    return None
                datos = leer_json(respuesta, MAX_TOKEN_RESP)
                token = datos.get("access_token")
                if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9._~+/=-]{1,65536}", token):
                    raise ErrorDiagnostico("No se recibió un token válido en la respuesta.")
                print("Token recibido; no se muestra ni se guarda.")
                print("Referencia consultacpe en JWT (sin verificar firma):",
                      "identificada" if referencia_consultacpe(token) else "no identificada")
                print("La autenticación por sí sola no confirma permiso de descarga.")
                return token
    finally:
        payload.clear()


def probar_descarga(token, identidad, receptor, mostrar_concepto=False):
    # Nueva sesión HTTP: no se reenvían cookies ni credenciales SOL.
    with requests.Session() as sesion:
        sesion.trust_env = False
        with sesion.get(url_candidata(identidad),
                        headers={"Authorization": "Bearer " + token, "Accept": "application/json"},
                        timeout=(10, 40), allow_redirects=False, verify=True, stream=True) as respuesta:
            estado = respuesta.status_code
            print("HTTP descarga:", estado)
            if estado != 200:
                print({401: "Token no aceptado por consultacpe.", 403: "Acceso denegado.",
                       404: "Ruta o comprobante no encontrado.", 429: "Límite de peticiones."}.get(
                       estado, "Respuesta no exitosa."))
                print("Prueba detenida; no se reintenta ni se modifican permisos.")
                return 1
            datos = leer_json(respuesta, MAX_RESP)
            concepto = comprobar_xml(datos, identidad, receptor)
            print("XML recuperado y coincidencia de identidad comprobada; firma no verificada.")
            if not concepto:
                print("El XML no contiene descripción de los ítems.")
                return 1
            print("Descripción extraída correctamente.")
            if mostrar_concepto:
                print("Concepto:", concepto)
            return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="Diagnóstico local para el permiso consultacpe.")
    opciones = parser.add_mutually_exclusive_group()
    opciones.add_argument("--probar-descarga", action="store_true",
                          help="Habilita una única consulta candidata para una compra propia.")
    opciones.add_argument("--diagnosticar-red", action="store_true",
                          help="Comprueba conectividad al host api-cpe, sin credenciales ni token.")
    parser.add_argument("--mostrar-concepto", action="store_true")
    args = parser.parse_args(argv)
    if args.mostrar_concepto and not args.probar_descarga:
        parser.error("--mostrar-concepto requiere --probar-descarga")
    token = None
    etapa = "conectividad pública" if args.diagnosticar_red else "autenticación"
    try:
        if args.diagnosticar_red:
            return diagnosticar_red()
        print("Laboratorio: host oficial SUNAT, ruta de descarga no documentada oficialmente.")
        print("Solo una autenticación" + (" y un GET de consulta." if args.probar_descarga else "."))
        print("No requiere navegador, no guarda datos ni modifica credenciales o permisos.")
        ruc = input("RUC de la empresa: ").strip()
        if not re.fullmatch(r"[0-9]{11}", ruc):
            raise ErrorDiagnostico("RUC de empresa inválido.")
        identidad = None
        if args.probar_descarga:
            identidad = identidad_compra(
                input("RUC del proveedor: ").strip(), input("Tipo CPE (01/03/07/08): ").strip(),
                input("Serie: ").strip(), input("Número: ").strip(),
                input("Fecha emisión (AAAA-MM-DD): ").strip())
            if identidad[0] == ruc:
                raise ErrorDiagnostico("Para esta prueba indica una compra de un proveedor.")
            if input("¿Es un comprobante de tu empresa y tienes autorización para consultar "
                     "consultacpe con tu aplicación registrada? (s/N): ").strip().lower() != "s":
                print("Prueba cancelada; no se enviaron solicitudes.")
                return 2
        usuario = input("Usuario SOL: ").strip()
        client_id = str(UUID(input("Client ID: ").strip()))
        with warnings.catch_warnings():
            warnings.simplefilter("error", GetPassWarning)
            clave = getpass("Clave SOL (oculta): ")
            secreto = getpass("Client Secret (oculto): ")
        if not usuario or not clave or not secreto:
            raise ErrorDiagnostico("Completa las credenciales.")
        token = solicitar_token(ruc, usuario, client_id, clave, secreto)
        clave = secreto = ""
        if not token:
            print("No se obtuvo token; prueba detenida.")
            return 1
        if args.probar_descarga:
            etapa = "descarga"
            print("Etapa: consulta de la ruta candidata en api-cpe.sunat.gob.pe")
            return probar_descarga(token, identidad, ruc, args.mostrar_concepto)
        return 0
    except (EOFError, KeyboardInterrupt, GetPassWarning):
        print("Prueba cancelada.")
        return 2
    except ErrorDiagnostico as error:
        print(str(error))
        return 1
    except requests.RequestException as error:
        print(f"Error de red en {etapa}: {clasificar_error_red(error)}.")
        print("No se reintentará.")
        return 1
    except Exception:
        # No imprimir excepciones remotas, credenciales, cuerpos ni trazas privadas.
        print("Prueba detenida por datos o respuesta no reconocidos.")
        return 1
    finally:
        token = None


if __name__ == "__main__":
    raise SystemExit(main())
