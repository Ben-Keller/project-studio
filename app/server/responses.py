"""Response encoding, HTML session injection and asset cache policy."""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler
import json
import mimetypes
from typing import Any

from app import auth as studio_auth


def _json_response(handler: BaseHTTPRequestHandler, payload: Any, status: int = 200) -> None:
    body = json.dumps(payload, indent=2).encode("utf-8")
    handler.send_response(status)
    handler.send_header("content-type", "application/json; charset=utf-8")
    handler.send_header("cache-control", "no-store")
    handler.send_header("content-length", str(len(body)))
    # Navigating away can cancel a card activity request while it is running.
    try:
        handler.end_headers()
        handler.wfile.write(body)
    except (BrokenPipeError, ConnectionResetError):
        handler.close_connection = True


def _text_response(handler: BaseHTTPRequestHandler, text: str, status: int = 200, content_type: str = "text/plain") -> None:
    if content_type == "text/html":
        text = studio_auth.inject(text)
    body = text.encode("utf-8")
    handler.send_response(status)
    handler.send_header("content-type", f"{content_type}; charset=utf-8")
    handler.send_header("cache-control", "no-store")
    handler.send_header("content-length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def _asset_response(handler: BaseHTTPRequestHandler, relative_path: str, resolve_asset) -> None:
    try:
        path = resolve_asset(relative_path)
        if path is None or path.name.lower() in {"credentials.html", "directory.html", "deliverables.html", "project-checks.html", "project-hub.html", "discovery.html"}:
            _text_response(handler, "Not found", status=404)
            return
        info = path.stat()
        etag = f'"{info.st_mtime_ns:x}-{info.st_size:x}"'
        # Only already-public visual/code assets may be cached. Documents and
        # metadata retain no-store and still pass through owner authentication.
        cacheable = path.suffix.lower() in ('.js', '.css', '.png', '.jpg', '.jpeg', '.webp', '.ico', '.svg', '.woff', '.woff2')
        if cacheable and handler.headers.get('If-None-Match') == etag:
            handler.send_response(304)
            handler.send_header("cache-control", "private, no-cache")
            handler.send_header("etag", etag)
            handler.end_headers()
            return
        data = path.read_bytes()
    except OSError:
        _text_response(handler, "Not found", status=404)
        return
    content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    handler.send_response(200)
    handler.send_header("content-type", content_type)
    handler.send_header("cache-control", "private, no-cache" if cacheable else "no-store")
    if cacheable:
        handler.send_header("etag", etag)
    handler.send_header("content-length", str(len(data)))
    handler.end_headers()
    handler.wfile.write(data)
