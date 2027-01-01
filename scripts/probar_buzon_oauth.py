"""Prueba aislada de OAuth SUNAT para el permiso controlmsg.

El scope es una hipotesis de investigacion, no una API de buzon documentada.
No se consulta el buzon ni se guardan credenciales o tokens.
"""
import base64
from getpass import GetPassWarning, getpass
import json
import re
from uuid import UUID
import warnings

import requests

SCOPE_EXPERIMENTAL = "https://api.sunat.gob.pe/v1/contribuyente/controlmsg"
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


def main():
    print("Laboratorio OAuth SUNAT: solo una solicitud al servidor oficial de token.")
    print("Scope experimental (no documentado para Buzon):", SCOPE_EXPERIMENTAL)
    print("No guarda datos ni consulta mensajes; no requiere navegador.")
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
    try:
        # TLS verificado, sin reintentos automaticos ni redirecciones.
        with requests.Session() as sesion:
            respuesta = sesion.post(url, data=payload, timeout=(10, 30),
                                    allow_redirects=False, verify=True)
            try:
                return informar_respuesta(respuesta)
            finally:
                respuesta.close()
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
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
