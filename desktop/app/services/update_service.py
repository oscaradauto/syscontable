from __future__ import annotations
import hashlib
import re
import subprocess
import sys
import tempfile
from pathlib import Path
import requests
from packaging.version import InvalidVersion, Version

from desktop.app.version import VERSION

GITHUB_REPOSITORY = "oscaradauto/syscontable"
RELEASES_API = f"https://api.github.com/repos/{GITHUB_REPOSITORY}/releases/latest"
CURRENT_VERSION = VERSION
TIMEOUT = (10, 60)

class UpdateError(RuntimeError):
    pass

def check_for_update() -> dict:
    """Consulta únicamente la última versión estable publicada en GitHub Releases."""
    try:
        response = requests.get(RELEASES_API, headers={"Accept": "application/vnd.github+json"}, timeout=TIMEOUT)
        if response.status_code == 404:
            return {"available": False, "message": "Todavía no hay versiones oficiales publicadas."}
        response.raise_for_status()
        release = response.json()
        tag = str(release.get("tag_name", "")).strip()
        try:
            latest = Version(tag.removeprefix("v"))
            current = Version(CURRENT_VERSION)
        except InvalidVersion as error:
            raise UpdateError("GitHub publicó una versión con formato no válido.") from error
        if release.get("draft") or release.get("prerelease"):
            raise UpdateError("La publicación encontrada no es una versión estable.")
        assets = {item.get("name"): item for item in release.get("assets", [])}
        installer_name = f"Syscontable-Setup-{latest}.exe"
        checksum_name = installer_name + ".sha256"
        if installer_name not in assets or checksum_name not in assets:
            raise UpdateError("La versión publicada no contiene el instalador y su SHA-256.")
        return {
            "available": latest > current,
            "current_version": str(current),
            "latest_version": str(latest),
            "release_name": release.get("name") or tag,
            "release_url": release.get("html_url", ""),
            "notes": release.get("body", ""),
            "installer": assets[installer_name]["browser_download_url"],
            "checksum": assets[checksum_name]["browser_download_url"],
            "installer_name": installer_name,
            "message": f"Hay una nueva versión disponible: {latest}." if latest > current else f"Syscontable está actualizado (versión {current}).",
        }
    except requests.RequestException as error:
        raise UpdateError(f"No se pudo consultar GitHub Releases: {error}") from error

def download_verified_installer(update: dict) -> Path:
    """Descarga el instalador y comprueba su SHA-256 antes de ejecutarlo."""
    try:
        installer_response = requests.get(update["installer"], timeout=TIMEOUT)
        installer_response.raise_for_status()
        checksum_response = requests.get(update["checksum"], timeout=TIMEOUT)
        checksum_response.raise_for_status()
    except requests.RequestException as error:
        raise UpdateError(f"No se pudo descargar la actualización: {error}") from error
    expected = checksum_response.text.strip().split()[0].lower()
    if not re.fullmatch(r"[0-9a-f]{64}", expected):
        raise UpdateError("El archivo de checksum publicado no tiene un SHA-256 válido.")
    content = installer_response.content
    if hashlib.sha256(content).hexdigest() != expected:
        raise UpdateError("La verificación de integridad falló. No se instalará el archivo.")
    destination_dir = Path(tempfile.gettempdir()) / "Syscontable" / "updates"
    destination_dir.mkdir(parents=True, exist_ok=True)
    destination = destination_dir / update["installer_name"]
    destination.write_bytes(content)
    return destination

def launch_installer(installer: Path) -> None:
    if not installer.is_file():
        raise UpdateError("No se encontró el instalador descargado.")
    if sys.platform != "win32":
        raise UpdateError("La instalación automática está disponible únicamente en Windows.")
    try:
        subprocess.Popen([str(installer), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/CLOSEAPPLICATIONS", "/RESTARTAPPLICATIONS"], close_fds=True)
    except OSError as error:
        raise UpdateError(f"No se pudo iniciar el instalador: {error}") from error
