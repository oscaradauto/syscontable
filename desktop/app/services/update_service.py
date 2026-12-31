from __future__ import annotations

import hashlib
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
from packaging.version import InvalidVersion, Version

from desktop.app.version import VERSION


GITHUB_REPOSITORY = "oscaradauto/syscontable"
RELEASES_API = f"https://api.github.com/repos/{GITHUB_REPOSITORY}/releases/latest"
TIMEOUT = (10, 60)
MAX_INSTALLER_SIZE = 250 * 1024 * 1024
ALLOWED_DOWNLOAD_HOSTS = {
    "github.com",
    "release-assets.githubusercontent.com",
    "objects.githubusercontent.com",
}


class UpdateError(RuntimeError):
    """Error controlado del mecanismo de actualización."""


def _download_response(url: str, *, stream: bool = False):
    current_url = url
    for _ in range(6):
        parsed = urlparse(current_url)
        if parsed.scheme != "https" or parsed.hostname not in ALLOWED_DOWNLOAD_HOSTS:
            raise UpdateError("GitHub devolvió una URL de descarga no autorizada.")

        response = requests.get(
            current_url,
            headers={"Accept": "application/octet-stream", "User-Agent": "Syscontable-Updater"},
            timeout=TIMEOUT,
            stream=stream,
            allow_redirects=False,
        )
        if response.status_code in (301, 302, 303, 307, 308):
            location = response.headers.get("Location")
            response.close()
            if not location:
                raise UpdateError("GitHub devolvió una redirección de descarga incompleta.")
            current_url = urljoin(current_url, location)
            continue

        try:
            response.raise_for_status()
            final_url = urlparse(response.url)
            if final_url.scheme != "https" or final_url.hostname not in ALLOWED_DOWNLOAD_HOSTS:
                raise UpdateError("La descarga terminó en un dominio no autorizado.")
            return response
        except Exception:
            response.close()
            raise

    raise UpdateError("La descarga excedió el número permitido de redirecciones.")


def check_for_update() -> dict:
    """Consulta únicamente la última versión estable publicada en GitHub Releases."""
    try:
        response = requests.get(
            RELEASES_API,
            headers={"Accept": "application/vnd.github+json", "User-Agent": "Syscontable-Updater"},
            timeout=TIMEOUT,
        )
        if response.status_code == 404:
            return {
                "available": False,
                "message": "Todavía no hay versiones oficiales publicadas.",
            }
        response.raise_for_status()
        release = response.json()
    except requests.RequestException as error:
        raise UpdateError(f"No se pudo consultar GitHub Releases: {error}") from error

    if release.get("draft") or release.get("prerelease"):
        raise UpdateError("La publicación encontrada no es una versión estable.")

    tag = str(release.get("tag_name", "")).strip()
    try:
        latest = Version(tag.removeprefix("v"))
        current = Version(VERSION)
    except InvalidVersion as error:
        raise UpdateError("GitHub publicó una versión con formato no válido.") from error

    base_result = {
        "current_version": str(current),
        "latest_version": str(latest),
        "release_name": release.get("name") or tag,
        "release_url": release.get("html_url", ""),
        "notes": release.get("body", ""),
    }
    if latest <= current:
        return {
            **base_result,
            "available": False,
            "message": f"Syscontable está actualizado (versión {current}).",
        }

    assets = {item.get("name"): item for item in release.get("assets", [])}
    installer_name = f"Syscontable-Setup-{latest}.exe"
    checksum_name = installer_name + ".sha256"
    installer_asset = assets.get(installer_name)
    checksum_asset = assets.get(checksum_name)
    if not installer_asset or not checksum_asset:
        raise UpdateError("La versión publicada no contiene el instalador y su SHA-256.")

    installer_url = installer_asset.get("browser_download_url", "")
    checksum_url = checksum_asset.get("browser_download_url", "")
    for asset_url in (installer_url, checksum_url):
        parsed = urlparse(asset_url)
        if parsed.scheme != "https" or parsed.hostname != "github.com":
            raise UpdateError("La publicación contiene una URL de descarga no válida.")

    return {
        **base_result,
        "available": True,
        "message": f"Hay una nueva versión disponible: {latest}.",
        "installer": installer_url,
        "checksum": checksum_url,
        "installer_name": installer_name,
    }


def download_verified_installer(update: dict, progress=None) -> Path:
    """Descarga en streaming y verifica SHA-256 antes de permitir la instalación."""
    def report(stage, downloaded=0, total=0):
        if progress is not None:
            progress(stage, downloaded, total)

    try:
        report("checksum")
        checksum_response = _download_response(update["checksum"])
        try:
            checksum_text = checksum_response.text.strip()
        finally:
            checksum_response.close()

        match = re.match(r"^([a-fA-F0-9]{64})(?:\s+(.+))?$", checksum_text)
        if not match:
            raise UpdateError("El archivo SHA-256 publicado no tiene un formato válido.")
        expected_hash = match.group(1).lower()
        checksum_filename = (match.group(2) or "").strip()
        if checksum_filename and checksum_filename != update["installer_name"]:
            raise UpdateError("El checksum no corresponde al instalador publicado.")

        destination_dir = Path(tempfile.gettempdir()) / "Syscontable" / "updates"
        destination_dir.mkdir(parents=True, exist_ok=True)
        destination = destination_dir / update["installer_name"]
        temporary = destination.with_name(destination.name + ".part")
        digest = hashlib.sha256()
        downloaded = 0

        installer_response = _download_response(update["installer"], stream=True)
        try:
            try:
                total = int(installer_response.headers.get("Content-Length", "0"))
            except (ValueError, TypeError):
                total = 0
            # Content-Length is dependable only for an uncompressed response.
            if installer_response.headers.get("Content-Encoding", "identity") != "identity":
                total = 0
            if total > MAX_INSTALLER_SIZE:
                raise UpdateError("El instalador supera el tamaño máximo permitido.")
            total = max(0, total)
            report("download", 0, total)
            with temporary.open("wb") as output:
                for chunk in installer_response.iter_content(chunk_size=1024 * 256):
                    if not chunk:
                        continue
                    downloaded += len(chunk)
                    if downloaded > MAX_INSTALLER_SIZE:
                        raise UpdateError("El instalador supera el tamaño máximo permitido.")
                    digest.update(chunk)
                    output.write(chunk)
                    # Never exceed 100% even if the server sent an incorrect length.
                    if total and downloaded > total:
                        total = 0
                    report("download", downloaded, total)
        except Exception:
            temporary.unlink(missing_ok=True)
            raise
        finally:
            installer_response.close()

        report("verify", downloaded, downloaded)
        if digest.hexdigest().lower() != expected_hash:
            temporary.unlink(missing_ok=True)
            raise UpdateError(
                "La verificación de integridad falló. El instalador descargado fue descartado."
            )
        os.replace(temporary, destination)
        report("ready", downloaded, downloaded)
        return destination
    except requests.RequestException as error:
        raise UpdateError(f"No se pudo descargar la actualización: {error}") from error
    except KeyError as error:
        raise UpdateError("La información de descarga está incompleta.") from error


def launch_installer(installer: Path) -> None:
    if not installer.is_file():
        raise UpdateError("No se encontró el instalador descargado.")
    if sys.platform != "win32":
        raise UpdateError("La instalación automática está disponible únicamente en Windows.")
    try:
        subprocess.Popen(
            [
                str(installer),
                "/SILENT",  # Inno Setup shows its actual installation progress.
                "/SP-",
                "/NORESTART",
                "/CLOSEAPPLICATIONS",
                "/NORESTARTAPPLICATIONS",
            ],
            close_fds=True,
            env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"},
        )
    except OSError as error:
        raise UpdateError(f"No se pudo iniciar el instalador: {error}") from error
