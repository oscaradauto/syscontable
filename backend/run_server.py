"""Punto de entrada para empaquetar la API local de Syscontable."""
import sys
import threading

import uvicorn

from backend.app.main import app
from backend.app.core.config import settings
from backend.app.core.local_auth import LOOPBACK_HOSTS
from backend.app.core.schema_upgrade import (
    SchemaUpgradeError, migration_head, upgrade_database,
)


def main():
    if sys.argv[1:] == ["--migration-info"]:
        print(f"Revisión Alembic incluida: {migration_head()}")
        return 0
    if getattr(sys, "frozen", False) or sys.argv[1:] == ["--migrate-only"]:
        try:
            revision = upgrade_database()
        except SchemaUpgradeError as error:
            print(f"No se pudo actualizar MySQL: {error}", file=sys.stderr)
            return 1
        except Exception as error:
            # No mostrar URL, parámetros SQL ni credenciales del entorno.
            print("No se pudo actualizar MySQL. Verifica el respaldo, la configuración "
                  f"y los permisos de migración ({type(error).__name__}).", file=sys.stderr)
            return 1
        print(f"Esquema MySQL actualizado: {revision}")
        if sys.argv[1:] == ["--migrate-only"]:
            return 0
        from desktop.app.version import VERSION
        app.state.packaged_version = VERSION
    if settings.API_HOST not in LOOPBACK_HOSTS:
        print("API_HOST debe ser una dirección local (127.0.0.1, localhost o ::1).", file=sys.stderr)
        return 1
    if getattr(sys, "frozen", False) and sys.argv[1:] == ["--managed-desktop"]:
        # The desktop owns a private stdin pipe. EOF means the desktop exited
        # (also on crash). Start watching only AFTER schema migration.
        server = uvicorn.Server(uvicorn.Config(
            app, host=settings.API_HOST, port=settings.API_PORT,
            log_level="info", proxy_headers=False,
        ))

        def wait_for_desktop():
            try:
                if sys.stdin is not None:
                    sys.stdin.read(1)
            except (OSError, ValueError):
                pass
            server.should_exit = True

        threading.Thread(target=wait_for_desktop, daemon=True).start()
        server.run()
    else:
        uvicorn.run(app, host=settings.API_HOST, port=settings.API_PORT, log_level="info", proxy_headers=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
