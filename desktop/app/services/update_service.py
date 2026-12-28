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
