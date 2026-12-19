
"""Read-only GitHub Releases client for YT Downloader.

Public releases are queried anonymously.
No GitHub credentials or tokens are embedded.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from urllib.parse import urlparse
from typing import Any


OWNER = "Koberxx-x"
REPOSITORY = "YT-Downloader"

API_URL = (
    f"https://api.github.com/repos/{OWNER}/{REPOSITORY}/releases/latest"
)

USER_AGENT = "YTDownloader-Updater/4.5.0"

MAX_RESPONSE_SIZE = 1_000_000


class GitHubUpdateError(Exception):
    """Base exception for update-check failures."""


class GitHubNotFoundError(GitHubUpdateError):
    """Release or repository not found."""


class GitHubRateLimitError(GitHubUpdateError):
    """GitHub API rate limit reached."""


class GitHubNetworkError(GitHubUpdateError):
    """Network or HTTP communication failure."""


class GitHubResponseError(GitHubUpdateError):
    """Invalid or unexpected GitHub response."""


def _version_tuple(value: str) -> tuple[int, ...]:
    """Parse a numeric application version."""

    text = str(value).strip().lstrip("vV")

    match = re.fullmatch(
        r"(\d+(?:\.\d+){1,3})(?:[-+].*)?",
        text,
    )

    if not match:
        raise ValueError(f"Formato de versión no válido: {value!r}")

    parts = tuple(
        int(part)
        for part in match.group(1).split(".")
    )

    # Normalize versions such as 4.5 and 4.5.0.
    return parts + (0,) * (4 - len(parts))


def _validate_github_url(value: Any) -> str:
    """Accept only HTTPS URLs hosted on github.com."""

    if not isinstance(value, str):
        return ""

    parsed = urlparse(value)

    if (
        parsed.scheme != "https"
        or parsed.hostname != "github.com"
        or parsed.username is not None
        or parsed.password is not None
    ):
        return ""

    return value


def fetch_latest_release(
    current_version: str,
    timeout: int = 12,
) -> dict[str, Any]:
    """Retrieve and validate the latest stable GitHub Release."""

    try:
        _version_tuple(current_version)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"Versión instalada no válida: {current_version!r}"
        ) from exc

    if not isinstance(timeout, (int, float)) or timeout <= 0:
        raise ValueError("El timeout debe ser un número positivo.")

    request = urllib.request.Request(
        API_URL,
        headers={
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": USER_AGENT,
        },
        method="GET",
    )

    try:
        with urllib.request.urlopen(
            request,
            timeout=timeout,
        ) as response:
            if response.status != 200:
                raise GitHubNetworkError(
                    f"GitHub respondió con HTTP {response.status}."
                )

            raw_data = response.read(MAX_RESPONSE_SIZE + 1)

    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise GitHubNotFoundError(
                "No se encontró una Release pública. "
                "Comprueba que el repositorio y la Release sean públicos."
            ) from exc

        if exc.code == 403 or exc.code == 429:
            raise GitHubRateLimitError(
                "GitHub ha limitado temporalmente las consultas. "
                "Inténtalo más tarde."
            ) from exc

        raise GitHubNetworkError(
            f"GitHub respondió con HTTP {exc.code}."
        ) from exc

    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise GitHubNetworkError(
            f"No se pudo conectar con GitHub: {exc}"
        ) from exc

    if len(raw_data) > MAX_RESPONSE_SIZE:
        raise GitHubResponseError(
            "La respuesta de GitHub supera el tamaño permitido."
        )

    try:
        payload = json.loads(raw_data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise GitHubResponseError(
            "GitHub devolvió una respuesta JSON no válida."
        ) from exc

    if not isinstance(payload, dict):
        raise GitHubResponseError(
            "El formato de respuesta de GitHub no es válido."
        )

    if payload.get("draft") or payload.get("prerelease"):
        raise GitHubResponseError(
            "La Release no es una versión estable."
        )

    tag = payload.get("tag_name")

    if not isinstance(tag, str) or not tag.strip():
        raise GitHubResponseError(
            "La Release no contiene una etiqueta válida."
        )

    try:
        latest = _version_tuple(tag)
        current = _version_tuple(current_version)
    except ValueError as exc:
        raise GitHubResponseError(
            f"Etiqueta de versión no válida: {tag!r}"
        ) from exc

    raw_assets = payload.get("assets", [])

    if not isinstance(raw_assets, list):
        raise GitHubResponseError(
            "La lista de archivos de la Release no es válida."
        )

    assets = []

    for asset in raw_assets:
        if not isinstance(asset, dict):
            continue

        name = asset.get("name")
        url = _validate_github_url(
            asset.get("browser_download_url")
        )

        if not isinstance(name, str) or not name.lower().endswith(".exe"):
            continue

        if not url:
            continue

        try:
            size = int(asset.get("size", 0))
        except (TypeError, ValueError):
            size = 0

        if size < 0:
            size = 0

        assets.append({
            "name": name,
            "url": url,
            "size": size,
        })

    release_url = _validate_github_url(
        payload.get("html_url")
    )

    return {
        "version": tag.strip().lstrip("vV"),
        "body": str(payload.get("body") or ""),
        "html_url": release_url,
        "assets": assets,
        "is_newer": latest > current,
    }
