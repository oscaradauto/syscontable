"""Laboratorio local de Buzón SOL; usar python -m scripts.probar_buzon_sunat."""
import argparse
import os
from getpass import getpass, GetPassWarning
import warnings

from desktop.app.services.buzon_laboratorio import (
    BuzonLabError, conectar_sol, consultar_bandejas, instalar_barrera, MAX_PAGES,
    categoria_error_navegador, origen_diagnostico,
)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Prueba local del listado de Buzón SOL (no lee el detalle).")
    parser.add_argument("--visible", action="store_true", help="Mostrar navegador si SOL exige intervención.")
    parser.add_argument("--con-codigo", action="store_true", help="No elegir automáticamente sin código; completa el método seguro en la ventana oficial.")
    parser.add_argument("--navegador", choices=("msedge", "chrome"), default="msedge")
    parser.add_argument("--paginas", type=int, choices=range(1, MAX_PAGES + 1), default=1)
    parser.add_argument("--mostrar-asuntos", action="store_true", help="Muestra asuntos privados solo en esta terminal.")
    args = parser.parse_args(argv)
    if args.con_codigo and not args.visible:
        parser.error("--con-codigo requiere --visible para la validación personal en SUNAT.")
    # Impedir trazas de depuración de fill que puedan incluir credenciales.
    os.environ.pop("DEBUG", None)
    os.environ.pop("PWDEBUG", None)
    try:
        from playwright.sync_api import sync_playwright, Error as BrowserError
    except ImportError:
        print("Falta Playwright. Instala requirements-buzon-lab.txt en el entorno de desarrollo.")
        return 2

    print("Prueba local. No guarda credenciales, sesiones, archivos ni datos en MySQL.")
    try:
        ruc = input("RUC de la empresa: ").strip()
        usuario = input("Usuario SOL: ").strip()
        # No recurrir a una lectura con eco si el terminal no admite getpass.
        with warnings.catch_warnings():
            warnings.simplefilter("error", GetPassWarning)
            clave = getpass("Clave SOL (oculta): ")
    except (EOFError, KeyboardInterrupt, GetPassWarning):
        print("\nPrueba cancelada. Usa una terminal con entrada protegida.")
        return 2

    bloqueos = None
    rutas_bloqueadas = set()
    etapa = "Preparando navegador"
    origen = "sin página"

    def informar(nombre):
        nonlocal etapa
        etapa = nombre
        print(f"Etapa: {nombre}...", flush=True)

    try:
        with sync_playwright() as pw:
            informar("Iniciando navegador")
            browser = pw.chromium.launch(channel=args.navegador, headless=not args.visible)
            try:
                # Perfil nuevo y temporal por prueba. Sin almacenamiento de
                # estado, service workers, capturas ni descargas.
                informar("Creando contexto privado")
                context = browser.new_context(service_workers="block", accept_downloads=False)
                page = None
                try:
                    bloqueos = instalar_barrera(context, rutas_bloqueadas)
                    page = context.new_page()
                    print("Conectando al menú SOL oficial...", flush=True)
                    frame, identidad = conectar_sol(page, ruc, usuario, clave, visible=args.visible, preferir_sin_codigo=not args.con_codigo, progreso=informar)
                    clave = ""
                    print("Menú SOL autenticado y visor localizado.", flush=True)
                    print("RUC del menú verificado." if identidad else
                          "Sesión nueva para el RUC ingresado; el menú no mostró un RUC verificable independientemente.")
                    informar("Consultando las dos bandejas sin abrir mensajes")
                    listados = consultar_bandejas(frame, args.paginas)
                    for tipo in (2, 1):
                        registros = [pagina for pagina in listados if pagina.tipo == tipo]
                        unicos = {}
                        for pagina in registros:
                            for mensaje in pagina.mensajes:
                                unicos.setdefault(mensaje.codigo, mensaje)
                        nombre = "Notificaciones" if tipo == 2 else "Mensajes"
                        print(f"\n{nombre}: {len(unicos)} filas únicas recuperadas en {len(registros)} página(s).")
                        if registros and registros[0].records is not None:
                            print(f"Cantidad informada por SUNAT: {registros[0].records} (no es un conteo verificado).")
                        if args.mostrar_asuntos:
                            for item in unicos.values():
                                adjuntos = item.adjuntos if item.adjuntos is not None else "?"
                                print(f"  {item.fecha or 'Sin fecha'} | {item.asunto or 'Sin asunto'} | Adjuntos: {adjuntos} | Estado SUNAT: {item.estado or '?'}")
                    print("\nPRUEBA DE LISTADO COMPLETADA. No se solicitaron detalles ni adjuntos.")
                    return 0
                finally:
                    origen = origen_diagnostico(page)
                    context.close()
            finally:
                browser.close()
    except BuzonLabError as ex:
        print(f"Prueba detenida: {ex}")
        print(f"Etapa: {etapa}. Origen: {origen}.")
        return 1
    except BrowserError as ex:
        # La excepción de Playwright puede incluir URLs y argumentos de fill.
        # Nunca imprimirla ni registrarla con datos de autenticación.
        print(f"No se pudo completar la interacción. Categoría: {categoria_error_navegador(ex)}.")
        print(f"Etapa: {etapa}. Origen: {origen}.")
        print("Si el problema es una validación de SUNAT, prueba --visible. No desactives las comprobaciones de seguridad del navegador.")
        return 1
    except KeyboardInterrupt:
        print("Prueba cancelada.")
        return 2
    except Exception:
        print("La prueba se detuvo por una respuesta inesperada. No se muestran datos privados.")
        print(f"Etapa: {etapa}. Origen: {origen}.")
        return 1
    finally:
        clave = ""
        if bloqueos is not None:
            print(f"Solicitudes de detalle bloqueadas: {bloqueos['detalle']}; otras solicitudes del visor bloqueadas: {bloqueos['otros']}.")
        if rutas_bloqueadas:
            print("Nombres de rutas del visor restringidas (sin parámetros): " + ", ".join(sorted(rutas_bloqueadas)))
        print("Sesión del navegador cerrada; no se guardó su estado.")


if __name__ == "__main__":
    raise SystemExit(main())
