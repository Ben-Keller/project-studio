"""Endpoint selection and command rewriting for local launchers."""
from __future__ import annotations

import re
import socket
from urllib.parse import urlparse

from app.launchers import AppLauncher

PORT_SEARCH_LIMIT = 60


def url_host_port(url: str) -> tuple[str, int] | None:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return None
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    return parsed.hostname, port


def _port_listening_host_port(host: str, port: int, timeout: float = 0.08) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def port_listening(url: str, timeout: float = 0.08) -> bool:
    endpoint = url_host_port(url)
    if endpoint is None:
        return False
    host, port = endpoint
    return _port_listening_host_port(host, port, timeout=timeout)


def url_with_port(url: str, port: int) -> str:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return url
    host = parsed.hostname
    netloc = f"{host}:{port}"
    if parsed.username:
        auth = parsed.username
        if parsed.password:
            auth += f":{parsed.password}"
        netloc = f"{auth}@{netloc}"
    return parsed._replace(netloc=netloc).geturl()


def url_origin(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return url
    port = parsed.port
    default_port = 443 if parsed.scheme == "https" else 80
    host = parsed.hostname
    netloc = host if not port or port == default_port else f"{host}:{port}"
    return parsed._replace(netloc=netloc, path="/", params="", query="", fragment="").geturl()


def app_health_url(app: AppLauncher, runtime_url: str | None = None) -> str:
    """Keep readiness probes cheap while preserving the user-facing app URL."""
    runtime_url = runtime_url or app.url
    health_url = str(getattr(app, "health_url", "") or "").strip()
    if not health_url:
        return runtime_url
    configured_endpoint = url_host_port(app.url)
    runtime_endpoint = url_host_port(runtime_url)
    if configured_endpoint and runtime_endpoint and configured_endpoint[1] != runtime_endpoint[1]:
        return url_with_port(health_url, runtime_endpoint[1])
    return health_url


def can_bind_port(host: str, port: int) -> bool:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            # A stopped server may leave connections in TIME_WAIT, not an active listener.
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            probe.bind((host, port))
            return True
    except OSError:
        return False


def available_port(host: str, preferred: int) -> int | None:
    if can_bind_port(host, preferred):
        return preferred
    for port in range(preferred + 1, preferred + PORT_SEARCH_LIMIT + 1):
        if port > 65535:
            break
        if can_bind_port(host, port):
            return port
    return None


def rewrite_command_port(command: str, old_port: int, new_port: int) -> tuple[str, bool]:
    if old_port == new_port:
        return command, False
    original = command
    replacements = (
        (rf"(--port\s+){old_port}\b", rf"\g<1>{new_port}"),
        (rf"(--port=){old_port}\b", rf"\g<1>{new_port}"),
        (rf"(--bind-port\s+){old_port}\b", rf"\g<1>{new_port}"),
        (rf"(PORT=){old_port}\b", rf"\g<1>{new_port}"),
        (rf"(RBAP_PORT=){old_port}\b", rf"\g<1>{new_port}"),
        (rf"(127\.0\.0\.1:){old_port}\b", rf"\g<1>{new_port}"),
        (rf"(localhost:){old_port}\b", rf"\g<1>{new_port}"),
    )
    for pattern, replacement in replacements:
        command = re.sub(pattern, replacement, command)
    # python -m http.server uses a positional port. Keep this intentionally narrow.
    command = re.sub(
        rf"(python3?\s+-m\s+http\.server\s+){old_port}\b",
        rf"\g<1>{new_port}",
        command,
    )
    return command, command != original
