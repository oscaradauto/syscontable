"""Lifecycle of the packaged local API (never stop a development server)."""
from __future__ import annotations

import os
import re
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import psutil
import requests

from desktop.app.version import VERSION

HOST = "127.0.0.1"
PORT = 8000
HEALTH_URL = f"http://{HOST}:{PORT}/api/v1/health"
BACKEND_NAME = "SyscontableBackend.exe"
PORT_CONFLICT = (
    "El puerto 8000 está ocupado por una API de desarrollo u otro proceso "
    "que Syscontable no puede cerrar de forma segura. Cierra ese servicio "
    "y vuelve a iniciar Syscontable."
)


def _health():
    # A health check must never use an environment proxy or follow a redirect.
    try:
        with requests.Session() as session:
            session.trust_env = False
            response = session.get(HEALTH_URL, timeout=1, allow_redirects=False)
            if response.status_code != 200:
                return None
            data = response.json()
    except (requests.RequestException, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _packaged_version(health):
    if not health or health.get("application") != "Syscontable" or health.get("status") != "ok":
        return None
    version = health.get("packaged_version")
    return version if isinstance(version, str) and re.fullmatch(r"\d+\.\d+\.\d+", version) else None


def _port_open():
    try:
        with socket.create_connection((HOST, PORT), timeout=0.5):
            return True
    except OSError:
        return False


def _wait_port_closed(timeout=10):
    deadline = time.monotonic() + timeout
    while _port_open():
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.2)
    return True


def _trusted_executable(path, install_dir, temp_dir):
    """Accept the installed binary or the precise former one-file layout."""
    path = Path(path).resolve()
    if path == (install_dir / BACKEND_NAME).resolve():
        return True
    return (
        path.name.lower() == BACKEND_NAME.lower()
        and path.parent.name.lower() == "backend"
        and re.fullmatch(r"_MEI\d+", path.parent.parent.name, re.IGNORECASE) is not None
        and path.parent.parent.parent == temp_dir.resolve()
    )


def _listener_pid():
    # Do not act on wildcard listeners, ambiguous connections or unknown PIDs.
    listeners = [
        item for item in psutil.net_connections(kind="tcp4")
        if item.status == psutil.CONN_LISTEN and item.laddr.port == PORT
    ]
    if len(listeners) != 1 or listeners[0].laddr.ip != HOST:
        return None
    return listeners[0].pid


def _stop_previous_packaged_api(expected_version):
    """Recovery after an explicit successful update, for legacy orphaned EXEs.

    Only the healthy listener, owned by this Windows account, with a known
    Syscontable executable path is eligible. Never kill a PID just for its port.
    The legacy binary has no graceful shutdown protocol.
    """
    if sys.platform != "win32" or not expected_version:
        raise RuntimeError(PORT_CONFLICT)
    try:
        pid = _listener_pid()
        if pid is None:
            raise RuntimeError(PORT_CONFLICT)
        target = psutil.Process(pid)
        owner = psutil.Process().username().casefold()
        executable = Path(target.exe()).resolve()
        if (target.username().casefold() != owner
                or not _trusted_executable(executable, Path(sys.executable).resolve().parent,
                                           Path(tempfile.gettempdir()))):
            raise RuntimeError(PORT_CONFLICT)
        # Check both the process identity (psutil detects PID reuse) and the
        # live listener again before stopping the old one-file process.
        if (not target.is_running() or _listener_pid() != pid
                or _packaged_version(_health()) != expected_version):
            raise RuntimeError(PORT_CONFLICT)

        if "--managed-desktop" in target.cmdline()[1:]:
            raise RuntimeError(
                "La API administrada aún se está cerrando. Espera unos segundos "
                "y vuelve a abrir Syscontable."
            )

        # PyInstaller's parent waits for the child and normally exits itself.
        # If it does not, stop only a parent with exactly the same binary/owner.
        parent = target.parent()
        if parent and (Path(parent.exe()).resolve() != executable
                       or parent.username().casefold() != owner):
            parent = None
        target.terminate()
        try:
            target.wait(timeout=10)
        except psutil.TimeoutExpired:
            raise RuntimeError("La API anterior no se cerró. Vuelve a abrir Syscontable.")
        if parent is not None:
            try:
                parent.wait(timeout=5)
            except psutil.TimeoutExpired:
                parent.terminate()
                parent.wait(timeout=5)
    except psutil.NoSuchProcess:
        pass  # It may already have shut down normally.
    except (psutil.Error, OSError) as error:
        raise RuntimeError(PORT_CONFLICT) from error
    if not _wait_port_closed():
        raise RuntimeError(PORT_CONFLICT)


def start_packaged_backend(*, after_update=False):
    """Start the API and only continue to credentials once it is ready."""
    if not getattr(sys, "frozen", False):
        return None

    backend_exe = Path(sys._MEIPASS) / "backend" / BACKEND_NAME
    if not backend_exe.is_file():
        raise RuntimeError("No se encontró el ejecutable local de la API.")

    health = _health()
    version = _packaged_version(health)
    if version == VERSION and not after_update:
        return None
    if health is not None or _port_open():
        if not after_update or not version:
            raise RuntimeError(PORT_CONFLICT)
        # Give an API that is already stopping a chance to release the port.
        if not _wait_port_closed(timeout=3):
            _stop_previous_packaged_api(version)

    try:
        process = subprocess.Popen(
            [str(backend_exe), "--managed-desktop"],
            cwd=str(Path(sys.executable).resolve().parent),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            stdin=subprocess.PIPE,
            env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"},
        )
    except OSError as error:
        raise RuntimeError("No se pudo iniciar la API local.") from error

    # Do not terminate the process halfway through a MySQL schema migration.
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        if process.poll() is not None:
            process.stdin.close()
            raise RuntimeError(
                "La API se cerró al iniciar. Verifica MySQL, el archivo .env y "
                "el estado de las migraciones. No fuerces la recreación de tablas."
            )
        health = _health()
        if _packaged_version(health) == VERSION:
            return process
        if health is not None:
            process.stdin.close()
            raise RuntimeError(PORT_CONFLICT)
        time.sleep(0.4)

    # EOF is picked up only after migration finishes; the server then exits.
    process.stdin.close()
    raise RuntimeError(
        "La API aún no respondió. Puede estar actualizando MySQL; "
        "espera y vuelve a abrir Syscontable. No interrumpas el proceso."
    )


def stop_packaged_backend(process):
    """Request graceful Uvicorn shutdown via the inherited private stdin pipe."""
    if process is None:
        return
    try:
        if process.stdin is not None:
            process.stdin.close()
        process.wait(timeout=25)
    except (OSError, subprocess.TimeoutExpired):
        # Do not forcibly kill a new API that is still completing a write.
        # EOF remains signalled and recovery can handle the legacy case later.
        return
