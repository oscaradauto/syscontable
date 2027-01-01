"""Prueba aislada de OAuth SUNAT para el permiso controlmsg.

El scope es una hipotesis de investigacion, no una API de buzon documentada.
Por defecto solo se solicita el token. --probar-ruta habilita un GET
a la ruta candidata, sin detalles ni adjuntos. Nada se guarda.
"""
import argparse
import base64
from getpass import GetPassWarning, getpass
import json
import re
from uuid import UUID
import warnings

import requests

SCOPE_EXPERIMENTAL = "https://api.sunat.gob.pe/v1/contribuyente/controlmsg"
RUTA_CANDIDATA = SCOPE_EXPERIMENTAL
MAX_RESPUESTA = 256 * 1024
TOKEN_BASE = "https://api-seguridad.sunat.gob.pe/v1/clientessol"
ERRORES_OAUTH = {
    "invalid_scope", "invalid_client", "invalid_grant", "unauthorized_client",
    "invalid_request", "unsupported_grant_type", "access_denied",
    "server_error", "temporarily_unavailable",
}


def incluye_scope(valor):
    """Devuelve None si no se informa un scope interpretable."""
    if isinstance(valor, str):
        return SCOPE_EXPERIMENTAL in valor.split()
    if isinstance(valor, list) and all(isinstance(x, str) for x in valor):
        return SCOPE_EXPERIMENTAL in valor
    return None


def scope_jwt_diagnostico(token):
    """Lee solo el claim scope localmente, sin verificar ni confiar en el JWT."""
    if not isinstance(token, str) or len(token) > 65536:
        return None
    partes = token.split(".")
    if len(partes) != 3:
        return None
    try:
        cuerpo = partes[1] + "=" * (-len(partes[1]) % 4)
        claims = json.loads(base64.urlsafe_b64decode(cuerpo))
        if isinstance(claims, dict):
            return incluye_scope(claims.get("scope"))
    except (ValueError, UnicodeError):
        pass
    return None


def informar_respuesta(respuesta):
    print(f"HTTP: {respuesta.status_code}")
    if 300 <= respuesta.status_code < 400:
        print("Redireccion no seguida. Prueba detenida.")
        return 1
    try:
        datos = respuesta.json()
    except ValueError:
        print("SUNAT no devolvio una respuesta JSON valida.")
        return 1
    if not isinstance(datos, dict):
        print("Formato de respuesta inesperado.")
        return 1
    token = datos.get("access_token")
    if respuesta.status_code == 200 and isinstance(token, str) and token.strip():
        print("Token recibido correctamente; no se muestra ni se guarda.")
        vence = datos.get("expires_in")
        if isinstance(vence, int) and not isinstance(vence, bool) and vence > 0:
            print(f"Expiracion: {vence} segundos.")
        scope = incluye_scope(datos.get("scope"))
        if scope is None:
            print("Scope en respuesta OAuth: no informado.")
        else:
            print(f"Scope experimental en respuesta OAuth: {'SI' if scope else 'NO'}.")
        claim = scope_jwt_diagnostico(token)
        if claim is not None:
            print(f"Claim scope del JWT (sin verificar): {'SI' if claim else 'NO'}.")
        print("Esto no demuestra autorizacion para listar el buzon.")
        return 0
    error = datos.get("error")
    print("Error OAuth:", error if isinstance(error, str) and error in ERRORES_OAUTH
          else "No identificado (respuesta privada omitida).")
    return 1


def diagnosticar_ruta(token):
    """Una sola consulta GET a la ruta candidata; nunca imprime el contenido."""
    print("\nEtapa 2: comprobando ruta candidata GET (no documentada).")
    print("Ruta:", RUTA_CANDIDATA)
    # Sesion nueva: solo se envia el Bearer, sin cookies ni Clave SOL.
    with requests.Session() as sesion:
        with sesion.get(RUTA_CANDIDATA,
                        headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
                        timeout=(10, 30), allow_redirects=False, verify=True,
                        stream=True) as respuesta:
            estado = respuesta.status_code
            print("HTTP ruta:", estado)
            if 300 <= estado < 400:
                print("Redireccion no seguida.")
                return 1
            avisos = {
                400: "Solicitud no aceptada; contrato de la API desconocido.",
                401: "Token no aceptado por esta ruta.",
                403: "Acceso denegado; no se intentaran alternativas.",
                404: "Ruta no encontrada; no demuestra que controlmsg no exista.",
                405: "GET no admitido; hace falta el metodo oficial.",
                429: "Limite de peticiones; no se reintentara.",
            }
            if estado != 200:
                print(avisos.get(estado, "Respuesta no exitosa; no se reintentara."))
                return 1
            tipo = respuesta.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
            es_json = tipo == "application/json" or tipo.endswith("+json")
            print("Tipo de respuesta:", "JSON" if es_json else "Otro/no informado")
            if not es_json:
                print("HTTP 200 sin JSON declarado; no confirma acceso al buzon.")
                return 1
            cuerpo = bytearray()
            for bloque in respuesta.iter_content(chunk_size=8192):
                if len(cuerpo) + len(bloque) > MAX_RESPUESTA:
                    print("Respuesta supera limite de diagnostico. No se muestra contenido.")
                    return 1
                cuerpo.extend(bloque)
            try:
                datos = json.loads(cuerpo)
            except (ValueError, UnicodeError):
                print("JSON invalido.")
                return 1
            if isinstance(datos, list):
                print("Estructura JSON: lista.")
                print("Elementos en la lista:", len(datos))
            elif isinstance(datos, dict):
                print("Estructura JSON: objeto.")
                # No imprimir claves arbitrarias, mensajes ni valores privados.
                for campo in ("rows", "records", "data", "mensajes", "notificaciones",
                              "total", "error", "errors", "message", "success"):
                    if campo in datos:
                        valor = datos[campo]
                        print(f"Campo conocido {campo}: presente."
                              + (f" Elementos: {len(valor)}." if isinstance(valor, list) else ""))
            else:
                print("Estructura JSON: escalar.")
            print("HTTP 200 con JSON no prueba por si solo que sea el buzon.")
            return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="Laboratorio de OAuth para controlmsg.")
    parser.add_argument("--probar-ruta", action="store_true",
                        help="Tras obtener token, prueba solo GET a la ruta candidata.")
    args = parser.parse_args(argv)
    print("Laboratorio OAuth SUNAT: una solicitud al servidor oficial de token.")
    print("Scope experimental (no documentado para Buzon):", SCOPE_EXPERIMENTAL)
    if args.probar_ruta:
        print("Tras el token: un GET experimental a la ruta candidata; sin detalles ni adjuntos.")
    else:
        print("Solo autenticacion; sin consulta al buzon.")
    print("No guarda datos ni requiere navegador.")
    try:
        ruc = input("RUC de la empresa: ").strip()
        usuario = input("Usuario SOL: ").strip()
        client_id = str(UUID(input("Client ID: ").strip()))
        with warnings.catch_warnings():
            warnings.simplefilter("error", GetPassWarning)
            clave = getpass("Clave SOL (oculta): ")
            secret = getpass("Client Secret (oculto): ")
        if not re.fullmatch(r"[0-9]{11}", ruc) or not usuario or not clave or not secret:
            print("Completa los datos de autenticacion. No se envio ninguna solicitud.")
            return 2
    except (EOFError, KeyboardInterrupt, GetPassWarning, ValueError):
        print("\nPrueba cancelada o Client ID invalido. No se envio ninguna solicitud.")
        return 2

    url = f"{TOKEN_BASE}/{client_id}/oauth2/token/"
    payload = {
        "grant_type": "password",
        "scope": SCOPE_EXPERIMENTAL,
        "client_id": client_id,
        "client_secret": secret,
        "username": ruc + usuario,
        "password": clave,
    }
    token = None
    try:
        # TLS verificado, sin reintentos automaticos ni redirecciones.
        with requests.Session() as sesion:
            respuesta = sesion.post(url, data=payload, timeout=(10, 30),
                                    allow_redirects=False, verify=True)
            try:
                resultado = informar_respuesta(respuesta)
                if resultado == 0 and args.probar_ruta:
                    token = respuesta.json()["access_token"]
            finally:
                respuesta.close()
        payload.clear()
        clave = secret = ""
        if token:
            return diagnosticar_ruta(token)
        return resultado
    except requests.exceptions.Timeout:
        print("SUNAT no respondio dentro del tiempo de espera.")
    except requests.exceptions.SSLError:
        print("No se pudo verificar la conexion TLS. Prueba detenida.")
    except requests.RequestException:
        print("Error de conexion con API Seguridad SUNAT.")
    except KeyboardInterrupt:
        print("\nPrueba cancelada.")
        return 2
    finally:
        payload.clear()
        clave = secret = ""
        token = None
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
