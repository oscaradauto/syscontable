"""Diagnostico publico OAuth/OIDC de SUNAT, sin autenticacion.

Las dos rutas son convenciones estandar, no endpoints confirmados de SUNAT.
No pide credenciales, no consulta el buzon ni sigue redirecciones.
"""
import json
import re
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

ORIGEN = "https://api-seguridad.sunat.gob.pe"
RUTAS = (
    "/.well-known/oauth-authorization-server",
    "/.well-known/openid-configuration",
)
MAX_BYTES = 128 * 1024
CAMPOS_URL = (
    "issuer", "authorization_endpoint", "token_endpoint",
    "jwks_uri", "device_authorization_endpoint", "service_documentation",
)
GRANTS_CONOCIDOS = {
    "authorization_code", "client_credentials", "password", "refresh_token",
    "implicit", "urn:ietf:params:oauth:grant-type:device_code",
    "urn:ietf:params:oauth:grant-type:token-exchange",
}


class SinRedireccion(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def url_publica_sunat(valor):
    if not isinstance(valor, str) or len(valor) > 1000 or not valor.isascii():
        return None
    try:
        url = urlsplit(valor)
        host = url.hostname or ""
        if (url.scheme != "https" or url.username or url.password
                or url.query or url.fragment or url.port not in (None, 443)
                or not (host == "sunat.gob.pe" or host.endswith(".sunat.gob.pe"))
                or not re.fullmatch(r"[A-Za-z0-9_/.:~-]*", url.path)):
            return None
        return valor
    except ValueError:
        return None


def mostrar_metadatos(datos):
    if not isinstance(datos, dict):
        print("JSON no es un objeto de metadatos.")
        return False
    encontrados = False
    for campo in CAMPOS_URL:
        if campo in datos:
            encontrados = True
            valor = url_publica_sunat(datos[campo])
            print(f"{campo}: {valor or 'presente (valor omitido)'}")
    grant_types = datos.get("grant_types_supported")
    if isinstance(grant_types, list):
        encontrados = True
        conocidos = [x for x in grant_types if isinstance(x, str) and x in GRANTS_CONOCIDOS]
        print("Grant types reconocidos:", ", ".join(conocidos) or "ninguno de los conocidos")
    scopes = datos.get("scopes_supported")
    if isinstance(scopes, list):
        encontrados = True
        print("Scopes anunciados:", len(scopes))
        contiene_controlmsg = False
        for scope in scopes[:200]:
            if isinstance(scope, str) and "controlmsg" in scope.lower():
                contiene_controlmsg = True
            publica = url_publica_sunat(scope)
            if publica:
                print(f"  Scope URL SUNAT: {publica}")
            elif isinstance(scope, str) and scope.lower() in {
                "openid", "profile", "email", "offline_access", "controlmsg"
            }:
                print(f"  Scope: {scope}")
        print("Referencia a controlmsg en scopes examinados:",
              "SI" if contiene_controlmsg else "NO")
        if len(scopes) > 200:
            print("Se examinaron solo los primeros 200 scopes.")
    if not encontrados:
        print("No aparecen los campos OAuth/OIDC esperados.")
    else:
        print("Metadatos informativos; no prueban autorizacion para consultar el buzon.")
    return encontrados


def consultar(opener, ruta):
    print(f"\nGET {ORIGEN}{ruta}")
    req = Request(ORIGEN + ruta, headers={"Accept": "application/json"},
                  method="GET")
    try:
        with opener.open(req, timeout=15) as respuesta:
            print("HTTP:", respuesta.status)
            if respuesta.status != 200:
                return False
            tipo = respuesta.headers.get_content_type()
            es_json = tipo == "application/json" or tipo.endswith("+json")
            print("Content-Type:", "JSON" if es_json else "Otro")
            if not es_json:
                print("No se publico JSON en esta ruta.")
                return False
            cuerpo = respuesta.read(MAX_BYTES + 1)
            if len(cuerpo) > MAX_BYTES:
                print("Respuesta demasiado grande; omitida.")
                return False
            try:
                return mostrar_metadatos(json.loads(cuerpo))
            except (ValueError, UnicodeError):
                print("JSON no valido; contenido omitido.")
                return False
    except HTTPError as exc:
        try:
            print("HTTP:", exc.code)
            if 300 <= exc.code < 400:
                print("Redireccion no seguida.")
            else:
                print("No se obtuvo metadata en esta ruta.")
        finally:
            exc.close()
    except (URLError, OSError, TimeoutError):
        print("Sin respuesta HTTP verificable.")
    return False


def main():
    print("Descubrimiento publico OAuth2/OIDC; SIN credenciales ni token.")
    print("Rutas estandar experimentales; TLS normal, sin redirecciones.")
    opener = build_opener(SinRedireccion())
    encontrados = [consultar(opener, ruta) for ruta in RUTAS]
    print("\nResultado:", "metadatos candidatos encontrados" if any(encontrados)
          else "no se pudo obtener metadatos publicos en las dos rutas probadas")
    print("Un resultado negativo no descarta otros endpoints de SUNAT.")
    return 0 if any(encontrados) else 1


if __name__ == "__main__":
    raise SystemExit(main())
