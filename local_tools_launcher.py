from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import signal
from functools import lru_cache, partial
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from dataclasses import dataclass
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_STUDIO_ROOT = SCRIPT_DIR
REPO_ROOT = PROJECT_STUDIO_ROOT
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from app.launchers import AppLauncher, LaunchProcess, apps_from_catalog, default_apps  # noqa: E402
from app import credentials as studio_credentials  # noqa: E402
from app import auth as studio_auth
from app import directory as project_directory
from app.paths import state_root, cli_command, mac_root
from app.registry import catalog
from app.storage import atomic_json
from app.server import pages, rendering
from app.server.pages import _app_loading_html
from app.server.rendering import _card_address, _tag_choices, _tag_folder
from app.server.responses import _json_response
from app.server.routes import StudioHandler
from app.runtime import processes as runtime_processes
# Preserve the launcher entry points used by existing callers and tests.
from app.runtime.ports import (
    url_host_port as _url_host_port,
    port_listening as _port_listening,
    url_with_port as _url_with_port,
    url_origin as _url_origin,
    app_health_url as _app_health_url,
    can_bind_port as _can_bind_port,
    available_port as _available_port,
    rewrite_command_port as _rewrite_command_port,
)
from app.runtime.processes import (
    describe_port_owners as _describe_port_owners,
    pid_alive as _pid_alive,
    read_pid as _read_pid,
    pids_for_port as _pids_for_port,
    process_port_pids as _process_port_pids,
)
from app import deployments
from app import projects as discovery
from app.workspace import preferences, MEDIA, portfolio_copy, preview_root
_CATALOG_LOCK = threading.Lock()
_user_catalog = catalog()

STATE_ROOT = state_root() / "launchers"
UI_STATE_DIR = state_root() / "launcher-ui"
PROJECT_STUDIO_ASSETS = SCRIPT_DIR / "assets"
STATUS_CACHE_TTL_SECONDS = 10.0
ITEM_EVENT_LIMIT = 40
_STATUS_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_STATUS_CACHE_LOCK = threading.Lock()
_CATALOG_REFRESH = threading.Lock()
_ITEM_STATE_LOCK = threading.Lock()
LOCAL_PATH = ":".join(
    [
        "/opt/homebrew/opt/node@22/bin",
        "/opt/homebrew/bin",
        "/usr/local/bin",
        "/Library/Frameworks/Python.framework/Versions/3.13/bin",
        "/Library/Frameworks/Python.framework/Versions/3.11/bin",
        "/usr/bin",
        "/bin",
        "/usr/sbin",
        "/sbin",
    ]
)

def _metadata(key):
    return _user_catalog['metadata'].get(key, {})


def _app_version_options(slug: str) -> tuple[dict[str, str], ...]:
    return deployments.options(_user_catalog, slug)


def _app_version_option(slug: str, requested: str = "") -> dict[str, str] | None:
    options = _app_version_options(slug)
    if not options:
        return None
    selected = requested or _metadata('APP_DEFAULT_VERSIONS').get(slug, "")
    return next((item for item in options if item["id"] == selected), options[0])


def _card_tags(slug: str) -> tuple[str, ...]:
    tags = set(_metadata('CARD_TAGS').get(slug, ()))
    group = _metadata('CARD_GROUPS').get(slug, {})
    if group.get("agency") == "undp-seh":
        tags.add("seh")
    if group.get("agency") == "gef" or "sgp" in slug:
        tags.add("sgp")
    if "matchgrant" in slug or slug == "foundation":
        tags.add("matchgrant")
    if "chaski" in slug:
        tags.add("chaski")
    return tuple(sorted(tags))


def _card_tag_labels(slug: str) -> list[str]:
    labels = {item["id"]: item["label"] for item in _user_catalog["metadata"].get("TAG_FILTERS", [])}
    return [labels[tag] for tag in _card_tags(slug) if tag in labels]


DEFAULT_RESOURCE_POLICY: dict[str, Any] = {"mode": "monitor", "label": "Local app"}



def _resource_policy(slug: str) -> dict[str, Any]:
    policy = dict(DEFAULT_RESOURCE_POLICY)
    policy.update(_metadata('RESOURCE_POLICIES').get(slug, {}))
    return policy


@dataclass(frozen=True)
class StaticLink:
    name: str
    slug: str
    url: str
    note: str
    icon_glyph: str
    icon_primary: str
    icon_secondary: str
    icon_accent: str
    icon_motif: str
    category: str = ""


@dataclass(frozen=True)
class PlaceholderTool:
    name: str
    slug: str
    note: str
    icon_glyph: str
    icon_primary: str
    icon_secondary: str
    icon_accent: str
    icon_motif: str
    category: str = ""


def _placeholder_tools() -> tuple[PlaceholderTool, ...]:
    return tuple(PlaceholderTool(**item) for item in _user_catalog['planned'])


def _static_links() -> tuple[StaticLink, ...]:
    return tuple(StaticLink(**item) for item in [*_user_catalog['links'], *deployments.extra_links(_user_catalog)])


def _status_url(url: str, timeout: float = 0.14) -> bool:
    return _probe_url(url, timeout)[0]


_FOLDER_DENIED = (
    "macOS is blocking this launched app from reading files in its project folder. "
    "Check Project Studio in System Settings → Privacy & Security → Files & Folders before retrying."
)


def _probe_url(url: str, timeout: float) -> tuple[bool, str]:
    """Use one response for readiness and diagnostics, even when compilation fails."""
    try:
        request = urllib.request.Request(url, headers={"Cache-Control": "no-cache"})
        with urllib.request.urlopen(request, timeout=timeout):
            return True, ""
    except urllib.error.HTTPError as exc:
        try:
            body = exc.read(2400).decode("utf-8", errors="replace").lower()
        except Exception:
            body = ""
        if "operation not permitted" in body or "eperm" in body or "no permission" in body:
            return False, _FOLDER_DENIED
        return False, f"Server is listening but returned HTTP {exc.code}. Stop and reopen this app after checking its logs."
    except Exception:
        return False, ""


def _mac_process_running(process_name: str) -> bool:
    pgrep = "/usr/bin/pgrep"
    if not Path(pgrep).exists():
        return False
    try:
        result = subprocess.run(
            [pgrep, "-x", process_name],
            capture_output=True,
            text=True,
            timeout=0.35,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0


def _browser_tab_match_settings(url: str) -> tuple[str, str, str, str]:
    parsed = urlparse(url)
    exact_url = url
    exact_url_without_slash = url[:-1] if url.endswith("/") else url
    host = (parsed.hostname or "").lower()
    path = parsed.path or "/"
    is_local = host in {"127.0.0.1", "localhost"}
    # Local apps are normally identified by port, so any path on that origin is
    # the same running app. Hosted links can share a domain, so root hosted URLs
    # must not match every sibling path on that host.
    allow_prefix = is_local or path not in {"", "/"}
    return exact_url, exact_url_without_slash, _url_origin(url), "1" if allow_prefix else "0"


def _focus_existing_browser_tab(url: str) -> dict[str, Any]:
    # Browsers do not expose tab focusing to ordinary web pages. Project Studio
    # can attempt it from the local macOS process through AppleScript, then fall
    # back cleanly when Automation permissions or browser support are unavailable.
    if os.environ.get("PROJECT_STUDIO_REUSE_BROWSER_TABS", "1").strip().lower() in {"0", "false", "no", "off"}:
        return {"attempted": False, "focused": False, "reason": "disabled"}
    if sys.platform != "darwin" or not url.startswith(("http://", "https://")):
        return {"attempted": False, "focused": False, "reason": "unsupported_platform"}
    osascript = "/usr/bin/osascript"
    if not Path(osascript).exists():
        return {"attempted": False, "focused": False, "reason": "osascript_missing"}

    exact_url, exact_url_without_slash, target_origin, allow_prefix = _browser_tab_match_settings(url)
    chromium_script = r'''
on run argv
  set exactUrl to item 1 of argv
  set exactUrlWithoutSlash to item 2 of argv
  set targetOrigin to item 3 of argv
  set allowPrefix to item 4 of argv
  set browserName to item 5 of argv
  tell application browserName
    repeat with w in windows
      set tabIndex to 0
      repeat with t in tabs of w
        set tabIndex to tabIndex + 1
        try
          set tabUrl to URL of t as text
          if tabUrl is exactUrl or tabUrl is exactUrlWithoutSlash or (allowPrefix is "1" and (tabUrl starts with exactUrl or tabUrl starts with targetOrigin)) then
            set active tab index of w to tabIndex
            set index of w to 1
            activate
            return "focused"
          end if
        end try
      end repeat
    end repeat
  end tell
  return "not_found"
end run
'''
    safari_script = r'''
on run argv
  set exactUrl to item 1 of argv
  set exactUrlWithoutSlash to item 2 of argv
  set targetOrigin to item 3 of argv
  set allowPrefix to item 4 of argv
  set browserName to item 5 of argv
  tell application browserName
    repeat with w in windows
      repeat with t in tabs of w
        try
          set tabUrl to URL of t as text
          if tabUrl is exactUrl or tabUrl is exactUrlWithoutSlash or (allowPrefix is "1" and (tabUrl starts with exactUrl or tabUrl starts with targetOrigin)) then
            set current tab of w to t
            set index of w to 1
            activate
            return "focused"
          end if
        end try
      end repeat
    end repeat
  end tell
  return "not_found"
end run
'''
    browsers = (
        ("Google Chrome", chromium_script),
        ("Safari", safari_script),
        ("Arc", chromium_script),
        ("Microsoft Edge", chromium_script),
    )
    attempted: list[dict[str, str]] = []
    for browser_name, script in browsers:
        if not _mac_process_running(browser_name):
            attempted.append({"browser": browser_name, "result": "not_running"})
            continue
        try:
            result = subprocess.run(
                [osascript, "-e", script, exact_url, exact_url_without_slash, target_origin, allow_prefix, browser_name],
                capture_output=True,
                text=True,
                timeout=1.6,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            attempted.append({"browser": browser_name, "result": type(exc).__name__})
            continue
        output = (result.stdout or result.stderr or "").strip()
        attempted.append({"browser": browser_name, "result": output or f"exit_{result.returncode}"})
        if result.returncode == 0 and output == "focused":
            return {"attempted": True, "focused": True, "browser": browser_name, "url": exact_url, "origin": target_origin}
    return {"attempted": True, "focused": False, "url": exact_url, "origin": target_origin, "allow_prefix": allow_prefix == "1", "attempts": attempted}


def _runtime_url_from_state(slug: str) -> str:
    state = _read_item_state(slug)
    value = state.get("runtime_url")
    return value if isinstance(value, str) and value else ""


def _effective_app_url(app: AppLauncher) -> str:
    runtime_url = _runtime_url_from_state(app.slug)
    if not runtime_url or runtime_url == app.url:
        return app.url
    configured_endpoint = _url_host_port(app.url)
    runtime_endpoint = _url_host_port(runtime_url) if runtime_url else None
    if configured_endpoint and runtime_endpoint and configured_endpoint[1] != runtime_endpoint[1]:
        state = _read_item_state(app.slug)
        dynamic_ports = state.get("dynamic_ports") if isinstance(state.get("dynamic_ports"), list) else []
        allowed_dynamic_port = any(
            isinstance(item, dict)
            and item.get("from") == configured_endpoint[1]
            and item.get("to") == runtime_endpoint[1]
            for item in dynamic_ports
        )
        if not allowed_dynamic_port:
            runtime_url = ""
    if runtime_url and _port_listening(runtime_url, timeout=0.04):
        return runtime_url
    return app.url


def _prepare_launch_process(app: AppLauncher, process: LaunchProcess) -> tuple[LaunchProcess | None, dict[str, Any]]:
    endpoint = _url_host_port(app.url)
    host = endpoint[0] if endpoint else "127.0.0.1"
    app_port = endpoint[1] if endpoint else None
    runtime_url = app.url
    ports = tuple(getattr(process, "ports", ()))
    details: dict[str, Any] = {
        "name": process.name,
        "repo": str(process.repo),
        "configured_command": process.command,
        "configured_ports": list(ports),
        "runtime_url": runtime_url,
        "dynamic_port": False,
        "diagnostic": "",
        "suggestions": [],
    }

    if _pid_file_running(app, process):
        details["already_running"] = True
        return None, details

    access_error = _repo_access_error(process.repo)
    if access_error:
        details["diagnostic"] = f"{process.name}: {access_error}"
        details["suggestions"] = ["Grant Project Studio access to the project folder, then relaunch the app."]
        return None, details

    blocked_ports = [port for port in ports if _pids_for_port(port)]
    if not blocked_ports:
        details["command"] = process.command
        details["ports"] = list(ports)
        return process, details

    # If the configured URL is already healthy, reuse it rather than starting a duplicate server.
    if _status_url(_app_health_url(app), timeout=0.12):
        details["already_running"] = True
        details["reused_existing_url"] = True
        return None, details

    # Otherwise try a dynamic port only when the app URL maps to one of the process ports.
    if app_port in ports:
        replacement_port = _available_port(host, app_port)
        if replacement_port and replacement_port != app_port:
            command, rewritten = _rewrite_command_port(process.command, app_port, replacement_port)
            if rewritten:
                new_ports = tuple(replacement_port if port == app_port else port for port in ports)
                runtime_url = _url_with_port(app.url, replacement_port)
                details.update(
                    {
                        "command": command,
                        "ports": list(new_ports),
                        "runtime_url": runtime_url,
                        "dynamic_port": True,
                        "dynamic_port_from": app_port,
                        "dynamic_port_to": replacement_port,
                        "port_conflict": _describe_port_owners(app_port),
                    }
                )
                return LaunchProcess(
                    name=process.name,
                    repo=process.repo,
                    command=command,
                    delay_seconds=process.delay_seconds,
                    ports=new_ports,
                ), details

    owners = "; ".join(f"{port}: {_describe_port_owners(port) or 'unknown process'}" for port in blocked_ports)
    details["diagnostic"] = f"Cannot start {app.name}: configured port(s) already in use by another process ({owners})."
    details["suggestions"] = [
        "Use Stop All in Project Studio, then launch again.",
        "Open the app logs to see whether a previous server failed to exit cleanly.",
        "If the port is used by another tool outside Project Studio, stop that process or update this app's configured port.",
    ]
    return None, details


def _repo_access_error(repo: Path) -> str | None:
    """Check the selected directory without opening an arbitrary project file."""
    try:
        with os.scandir(repo) as entries:
            next(entries, None)
    except (FileNotFoundError, NotADirectoryError):
        return f"Missing repo: {repo}"
    except PermissionError:
        return (
            "macOS denied access to this project folder. Check Project Studio in "
            "System Settings → Privacy & Security → Files & Folders before retrying."
        )
    except OSError as exc:
        return f"Cannot read project folder: {exc}"
    return None


def _permission_diagnostic(app: AppLauncher) -> str:
    text = _logs(app).lower()
    if "operation not permitted" in text or "eperm" in text or "no permission to list directory" in text:
        return _FOLDER_DENIED
    return ""


def _item_state_dir(slug: str) -> Path:
    safe_slug = "".join(char for char in slug if char.isalnum() or char in {"-", "_"}).strip("-_") or "unknown"
    target = UI_STATE_DIR / "items" / safe_slug
    return target


def _item_state_file(slug: str) -> Path:
    return _item_state_dir(slug) / "state.json"


def _read_item_state(slug: str) -> dict[str, Any]:
    path = _item_state_file(slug)
    if not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _write_item_state(slug: str, state: dict[str, Any]) -> None:
    atomic_json(_item_state_file(slug), state, sort_keys=True)


def _utc_stamp(epoch: int | None = None) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(epoch or int(time.time())))


def _record_item_event(slug: str, action: str, *, ok: bool = True, message: str = "", details: dict[str, Any] | None = None) -> dict[str, Any]:
    now = int(time.time())
    details = details or {}
    with _ITEM_STATE_LOCK:
        state = _read_item_state(slug)
        state["slug"] = slug
        state["updated_at"] = now
        state["updated_at_iso"] = _utc_stamp(now)
        if action in {"launch", "open"}:
            state["launch_count"] = int(state.get("launch_count") or 0) + 1
            state["last_opened_at"] = now
            state["last_opened_at_iso"] = _utc_stamp(now)
            state["last_launch_at"] = now
            state["last_launch_at_iso"] = _utc_stamp(now)
            state["last_launch_ok"] = bool(ok)
            state["last_launch_message"] = message
            runtime_url = details.get("runtime_url")
            if isinstance(runtime_url, str) and runtime_url:
                state["runtime_url"] = runtime_url
            runtime_health_url = details.get("runtime_health_url")
            if isinstance(runtime_health_url, str) and runtime_health_url:
                state["runtime_health_url"] = runtime_health_url
            runtime_ports = details.get("runtime_ports")
            if isinstance(runtime_ports, list):
                state["runtime_ports"] = runtime_ports
            dynamic_ports = details.get("dynamic_ports")
            if isinstance(dynamic_ports, list):
                state["dynamic_ports"] = dynamic_ports
            state["last_launch_diagnostic"] = details.get("diagnostic", "")
            state["last_launch_suggestions"] = details.get("suggestions", []) if isinstance(details.get("suggestions"), list) else []
        elif action == "stop":
            state["stop_count"] = int(state.get("stop_count") or 0) + 1
            state["last_stop_at"] = now
            state["last_stop_at_iso"] = _utc_stamp(now)
            state["last_stop_ok"] = bool(ok)
            state["last_stop_message"] = message
            state.pop("runtime_url", None)
            state.pop("runtime_health_url", None)
            state.pop("runtime_ports", None)
            state.pop("dynamic_ports", None)
        elif action == "start_process":
            state["last_process_start_at"] = now
            state["last_process_start_at_iso"] = _utc_stamp(now)
        if not ok and (details.get("diagnostic") or message):
            state["last_error"] = details.get("diagnostic") or message
        elif ok and action in {"launch", "open"}:
            state["last_error"] = ""
        event = {
            "at": now,
            "at_iso": _utc_stamp(now),
            "action": action,
            "ok": bool(ok),
            "message": message,
            "details": details,
        }
        events = state.get("events") if isinstance(state.get("events"), list) else []
        state["events"] = [event] + events[: ITEM_EVENT_LIMIT - 1]
        _write_item_state(slug, state)
        return state


def _runtime_state(slug: str) -> dict[str, Any]:
    state = _read_item_state(slug)
    events = state.get("events") if isinstance(state.get("events"), list) else []
    return {
        "last_opened_at": int(state.get("last_opened_at") or 0),
        "last_opened_at_iso": state.get("last_opened_at_iso", ""),
        "last_launch_at": int(state.get("last_launch_at") or 0),
        "last_launch_at_iso": state.get("last_launch_at_iso", ""),
        "last_launch_ok": bool(state.get("last_launch_ok", True)),
        "last_launch_message": state.get("last_launch_message", ""),
        "last_stop_at": int(state.get("last_stop_at") or 0),
        "last_stop_at_iso": state.get("last_stop_at_iso", ""),
        "last_stop_message": state.get("last_stop_message", ""),
        "launch_count": int(state.get("launch_count") or 0),
        "stop_count": int(state.get("stop_count") or 0),
        "last_error": state.get("last_error", ""),
        "runtime_url": state.get("runtime_url", ""),
        "runtime_health_url": state.get("runtime_health_url", ""),
        "runtime_ports": state.get("runtime_ports", []),
        "dynamic_ports": state.get("dynamic_ports", []),
        "last_launch_diagnostic": state.get("last_launch_diagnostic", ""),
        "last_launch_suggestions": state.get("last_launch_suggestions", []),
        "recent_events": events[:8],
    }


def _process_setup_health(process: LaunchProcess) -> dict[str, Any]:
    repo_exists = process.repo.exists()
    repo_access_error = _repo_access_error(process.repo) if repo_exists else f"Missing repo: {process.repo}"
    command_configured = bool(str(process.command or "").strip())
    issues = []
    if not repo_exists:
        issues.append("repo_missing")
    if repo_access_error:
        issues.append("repo_inaccessible")
    if not command_configured:
        issues.append("command_missing")
    return {
        "name": process.name,
        "repo": str(process.repo),
        "repo_exists": repo_exists,
        "repo_accessible": repo_exists and not repo_access_error,
        "repo_access_error": repo_access_error,
        "command_configured": command_configured,
        "ports": list(process.ports),
        "issues": issues,
        "ready": not issues,
    }


def _app_setup_health(app: AppLauncher) -> dict[str, Any]:
    processes = [_process_setup_health(process) for process in app.processes]
    asset_summary = _card_asset_summary(app.slug)
    issues = []
    for process in processes:
        issues.extend(f"{process['name']}:{issue}" for issue in process["issues"])
    issues.extend(f"asset_missing:{item}" for item in asset_summary.get("configured_missing", []))
    if not _card_reference_url(app.slug, "doc"):
        issues.append("doc_missing")
    return {
        "ready": not issues,
        "issues": issues,
        "processes": processes,
        "assets": asset_summary,
    }


def _static_setup_health(slug: str) -> dict[str, Any]:
    asset_summary = _card_asset_summary(slug)
    issues = [f"asset_missing:{item}" for item in asset_summary.get("configured_missing", [])]
    if not _card_reference_url(slug, "doc"):
        issues.append("doc_missing")
    return {"ready": not issues, "issues": issues, "assets": asset_summary}


def _app_state_dir(app: AppLauncher) -> Path:
    target = STATE_ROOT / app.slug
    target.mkdir(parents=True, exist_ok=True)
    return target


def _pid_file(app: AppLauncher, process: LaunchProcess) -> Path:
    return _app_state_dir(app) / f"{process.name}.pid"


def _log_file(app: AppLauncher, process: LaunchProcess) -> Path:
    return _app_state_dir(app) / f"{process.name}.log"


def _launcher_log(app: AppLauncher) -> Path:
    return _app_state_dir(app) / "launcher.log"


def _pid_file_running(app: AppLauncher, process: LaunchProcess) -> bool:
    return runtime_processes.pid_file_running(_pid_file(app, process))


def _process_running(app: AppLauncher, process: LaunchProcess) -> bool:
    if _pid_file_running(app, process):
        return True
    # A bare port owner only counts when the app URL is healthy.
    runtime_url = _effective_app_url(app)
    return bool(_process_port_pids(process)) and _status_url(
        _app_health_url(app, runtime_url), timeout=0.08,
    )


def _app_status(app: AppLauncher) -> dict[str, Any]:
    """Active readiness check for an explicit launch or status request."""
    runtime_url = _effective_app_url(app)
    history = _runtime_state(app.slug)
    dynamic_port_map = {
        int(item["from"]): int(item["to"])
        for item in history.get("dynamic_ports", [])
        if isinstance(item, dict) and isinstance(item.get("from"), int) and isinstance(item.get("to"), int)
    }
    runtime_health_url = _app_health_url(app, runtime_url)
    ready, failure = _probe_url(runtime_health_url, timeout=0.5)
    processes = []
    for process in app.processes:
        managed = _pid_file_running(app, process)
        pid = _read_pid(_pid_file(app, process)) if managed else None
        port_pids = _process_port_pids(process) if managed or ready else []
        running = managed or bool(port_pids)
        if pid is None and port_pids:
            pid = port_pids[0]
        display_ports = [dynamic_port_map.get(port, port) for port in getattr(process, "ports", ())]
        processes.append(
            {
                "name": process.name,
                "repo": str(process.repo),
                "command": process.command,
                "running": running,
                "pid": pid,
                "pids": sorted(set(([pid] if pid else []) + port_pids)),
                "ports": display_ports,
                "configured_ports": list(getattr(process, "ports", ())),
            }
        )
    listening = ready or bool(failure) or _port_listening(runtime_url)
    any_process_running = any(item["running"] for item in processes)
    diagnostic = ""
    suggestions: list[str] = []
    if listening and not ready:
        diagnostic = _permission_diagnostic(app) or failure
    elif any_process_running and not ready:
        diagnostic = "Some processes are running, but the app URL is not ready. Stop and reopen this app after checking its logs."
        suggestions = ["Open logs for this app and look for dependency, build, or permission errors."]
    elif (
        not ready
        and history.get("last_launch_at", 0) > history.get("last_stop_at", 0)
        and not history.get("last_launch_ok", True)
    ):
        diagnostic = str(
            history.get("last_launch_diagnostic")
            or "The app process exited during startup. Open its logs for the startup error."
        )
        suggestions = list(history.get("last_launch_suggestions", []))
    return {
        "name": app.name,
        "slug": app.slug,
        "url": runtime_url,
        "configured_url": app.url,
        "runtime_url": runtime_url,
        "health_url": runtime_health_url,
        "configured_health_url": _app_health_url(app, app.url),
        "note": app.note,
        "ready": ready,
        "running": any_process_running or listening,
        "blocked": failure == _FOLDER_DENIED,
        "listening": listening,
        "diagnostic": diagnostic,
        "suggestions": [] if ready else (suggestions or history.get("last_launch_suggestions", [])),
        "processes": processes,
        "history": history,
    }


def _local_preview(app, process, record, root, manifest):
    """Recognize a verified Studio wrapper for an explicitly local preview only."""
    if (record.get('toolchain') != 'studio' or record.get('kind') != 'dev-server'
            or root != process.repo or str(root) != record.get('root')
            or str(root / '.studio-secrets.json') not in record.get('dependencies', {})
            or process not in app.processes):
        return False
    profiles = manifest.get('profiles')
    local = manifest.get('local_profiles')
    if (not isinstance(profiles, dict) or not isinstance(local, list)
            or not all(isinstance(name, str) for name in local) or local.count('preview') != 1):
        return False
    # A bundled interpreter may replace the developer's virtual environment.
    # Both declarations must select the same single mode. Never infer it from
    # the card name, a substring, a shell pipeline or a failed vault request.
    preview = profiles.get('preview')
    if (not isinstance(preview, list) or len(preview) != 1 or not isinstance(preview[0], list)
            or len(preview[0]) != 3 or preview[0][:2] != ['/bin/bash', '-c']
            or not isinstance(preview[0][2], str)
            or not re.fullmatch(r'(?:\.venv/bin/)?python3? (?:[\w-]+/)*[\w-]+\.py --preview', preview[0][2])):
        return False
    match = re.fullmatch(
        r'(?:export (?:(?:ASTRO_TELEMETRY_DISABLED|NEXT_TELEMETRY_DISABLED|PYTHONDONTWRITEBYTECODE)=1 )+&& )?'
        + re.escape(app.slug) + r' "\$STUDIO_TOOLS/([\w-]+\.py)" --preview'
        r'((?: --[a-z-]+-port [1-9][0-9]{0,4})*)', process.command)
    if not match:
        return False
    flags = match[2].split()
    ports = [int(port) for port in flags[1::2]]
    if len(set(flags[::2])) != len(ports) or sorted(ports) != sorted(process.ports):
        return False
    tools = discovery.tools()
    runner = tools / 'bin' / app.slug
    script = tools / match[1]
    return (runner.is_file() and runner.resolve() == runner and os.access(runner, os.X_OK)
            and script.is_file() and script.resolve() == script)


def _start_process(app: AppLauncher, process: LaunchProcess, *, folder_checked: bool = False) -> bool:
    if _pid_file_running(app, process):
        return False
    # Immediate starts just checked this folder in _prepare_launch_process.
    # Delayed and standalone starts need a fresh check.
    access_error = None if folder_checked else _repo_access_error(process.repo)
    if access_error:
        with _launcher_log(app).open("a", encoding="utf-8") as fh:
            fh.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] Cannot start {process.name}: {access_error}\n")
        return False
    log_path = _log_file(app, process)
    try:
        record = discovery.verified(app.slug)
        if record and _find_app(app.slug) != app:
            return False
    except ValueError:
        return False
    env = discovery.environment(record.get('toolchain','studio'))
    if not record:
        env["PATH"] = f"{discovery.tools()}/bin:{LOCAL_PATH}:{env['PATH']}"
    launch_args = ["/bin/bash", "-c", process.command]
    # A linked project uses the same development-only runner as Codex and Claude.
    from studio_cli import find_manifest
    try:
        root, manifest = find_manifest(process.repo)
    except studio_credentials.CredentialError as exc:
        if any((folder / '.studio-secrets.json').exists() for folder in (process.repo, *process.repo.parents)):
            with log_path.open('a', encoding='utf-8') as log:
                log.write(str(exc) + '\n')
            return False
    else:
        if not _local_preview(app, process, record, root, manifest):
            launch_args = cli_command() + ["_run", "--", *launch_args]
    proc = runtime_processes.spawn(process, launch_args, env, log_path)
    _children[(app.slug, process.name)] = proc
    _pid_file(app, process).write_text(f"{proc.pid}\n", encoding="utf-8")
    with _launcher_log(app).open("a", encoding="utf-8") as fh:
        fh.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] Started {process.name} pid={proc.pid}\n")
    return True


# A live child handle proves ownership. Never infer it from a listening port.
_children = {}
_app_locks = {}


def _start_app(app: AppLauncher, *, restart=False) -> dict[str, Any]:
    lock = _app_locks.setdefault(app.slug, threading.Lock())
    if not lock.acquire(False):
        return dict(blocked=True, diagnostic='Another action is in progress.')
    try:
        if restart:
            discovery.verified(app.slug)
            deadline = runtime_processes.stop_for_restart(app, _children)
            while _port_listening(_effective_app_url(app)):
                if time.monotonic() >= deadline:
                    raise ValueError('The port is still busy. Check the app logs.')
                time.sleep(.1)
        return _launch_app(app)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        return dict(blocked=True, diagnostic=str(exc))
    finally:
        lock.release()


def _launch_app(app: AppLauncher) -> dict[str, Any]:
    try:
        record = discovery.prepare_launch(app.slug)
    except (ValueError,OSError,subprocess.SubprocessError) as error:
        return {**_default_status(app), 'ready': False, 'blocked': True, 'diagnostic': str(error)}
    if record.get('kind') in ('script','desktop') and app.url=='http://127.0.0.1:1/':
        started = [p.name for p in app.processes if _start_process(app,p)]
        return {**_default_status(app), 'standalone':True, 'started':started,
                'diagnostic':'Started '+', '.join(started) if started else 'Already running or unavailable. Check logs.'}
    started: list[str] = []
    immediate_starts: list[LaunchProcess] = []
    blockers: list[str] = []
    suggestions: list[str] = []
    plans: list[dict[str, Any]] = []
    dynamic_ports: list[dict[str, int]] = []
    runtime_url = _effective_app_url(app)

    already_ready, failure = _probe_url(_app_health_url(app, runtime_url), timeout=0.5)
    if failure == _FOLDER_DENIED:
        return {**_default_status(app), "blocked": True, "diagnostic": failure}
    if already_ready:
        started.append("existing healthy server")
    else:
        for process in app.processes:
            prepared_process, plan = _prepare_launch_process(app, process)
            plans.append(plan)
            runtime_url = str(plan.get("runtime_url") or runtime_url)
            if plan.get("dynamic_port"):
                dynamic_ports.append({"from": int(plan["dynamic_port_from"]), "to": int(plan["dynamic_port_to"])})
                with _launcher_log(app).open("a", encoding="utf-8") as fh:
                    fh.write(
                        f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] Port {plan['dynamic_port_from']} occupied; "
                        f"launching {process.name} on {plan['dynamic_port_to']} for {runtime_url}. "
                        f"Owner: {plan.get('port_conflict', 'unknown')}\n"
                    )
            if plan.get("diagnostic"):
                blockers.append(str(plan["diagnostic"]))
                suggestions.extend(str(item) for item in plan.get("suggestions", []))
                with _launcher_log(app).open("a", encoding="utf-8") as fh:
                    fh.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] Launch blocked: {plan['diagnostic']}\n")
                continue
            if plan.get("already_running"):
                started.append(f"{process.name} already running")
                continue
            if prepared_process is None:
                continue
            if prepared_process.delay_seconds:
                threading.Timer(prepared_process.delay_seconds, _start_process, args=(app, prepared_process)).start()
                started.append(f"{prepared_process.name} scheduled")
                continue
            if _start_process(app, prepared_process, folder_checked=True):
                started.append(prepared_process.name)
                immediate_starts.append(prepared_process)
            elif not _process_running(app, prepared_process):
                blockers.append(
                    f"{prepared_process.name}: the process could not be started. "
                    "Open the app log for the startup error."
                )
                suggestions.append(
                    "Open logs for this app and check the most recent startup error."
                )

    # Give newly started processes a short, bounded survival window. This catches
    # commands that spawn successfully but immediately exit after an import,
    # configuration, lock, or bind error.
    if immediate_starts:
        settle_deadline = time.monotonic() + 3.0
        while time.monotonic() < settle_deadline:
            # Wait for a listener without repeatedly requesting a compiling page.
            if _port_listening(runtime_url):
                break
            if not any(_pid_file_running(app, process) for process in immediate_starts):
                break
            time.sleep(0.25)

    # The loading page continues polling if a surviving server is still warming up.
    status = _default_status(app)
    status["url"] = runtime_url
    status["runtime_url"] = runtime_url
    status["configured_url"] = app.url
    status["health_url"] = _app_health_url(app, runtime_url)
    status["configured_health_url"] = _app_health_url(app, app.url)
    status["listening"] = _port_listening(runtime_url, timeout=0.08)
    status["ready"] = already_ready
    if not already_ready and status["listening"]:
        status["ready"], failure = _probe_url(status["health_url"], timeout=2.5)
        if failure == _FOLDER_DENIED:
            status["blocked"] = True
            blockers.append(failure)
    status["running"] = status["listening"] or any(
        _process_running(app, process) for process in app.processes
    )
    if immediate_starts and not (status["ready"] or status["running"]):
        blockers.append(
            "The app process exited during startup. Open its logs for the startup error."
        )
        suggestions.extend(
            [
                "Open logs for this app and check the most recent startup error.",
                "Resolve the reported configuration, dependency, lock, or port issue, then relaunch.",
            ]
        )
    runtime_diagnostic = ""
    if status["listening"] and not status["ready"]:
        still_warming = bool(immediate_starts) and any(
            _pid_file_running(app, process) for process in immediate_starts
        )
        if not still_warming:
            runtime_diagnostic = _permission_diagnostic(app) or failure
    status["diagnostic"] = "; ".join(blockers) or runtime_diagnostic
    if status["diagnostic"] and not suggestions:
        suggestions = [
            "Open logs for this app and check the most recent startup error.",
            "Stop the app and relaunch after resolving the reported issue.",
        ]
    status["suggestions"] = list(dict.fromkeys(suggestions))
    status["started"] = started
    status["launch_plan"] = plans
    runtime_ports = []
    endpoint = _url_host_port(runtime_url)
    if endpoint:
        runtime_ports.append(endpoint[1])
    launch_ok = bool(status["ready"] or status["running"]) and not bool(status["diagnostic"])
    launch_message = ", ".join(started) or status["diagnostic"] or ("ready" if status["ready"] else "launch requested")
    _record_item_event(
        app.slug,
        "launch",
        ok=launch_ok,
        message=launch_message,
        details={
            "started": started,
            "ready": status["ready"],
            "running": status["running"],
            "listening": status["listening"],
            "diagnostic": status["diagnostic"],
            "suggestions": status["suggestions"],
            "runtime_url": runtime_url,
            "runtime_health_url": status.get("health_url", ""),
            "runtime_ports": runtime_ports,
            "dynamic_ports": dynamic_ports,
            "launch_plan": plans,
        },
    )
    status["history"] = _runtime_state(app.slug)
    with _STATUS_CACHE_LOCK:
        _STATUS_CACHE[app.slug] = (time.monotonic(), status)
    return status

def _stop_app(app: AppLauncher) -> dict[str, Any]:
    processes = [
        runtime_processes.stop_process(process, _pid_file(app, process), _launcher_log(app))
        for process in app.processes
    ]
    deadline = time.monotonic() + 1.2
    while time.monotonic() < deadline and _port_listening(app.url, timeout=0.04):
        time.sleep(0.08)
    status = _default_status(app)
    configured_url = app.url
    status["url"] = configured_url
    status["runtime_url"] = configured_url
    status["processes"] = [
        {
            "name": process.name,
            "repo": str(process.repo),
            "command": process.command,
            "running": False,
            "pid": None,
            "pids": [],
            "ports": list(getattr(process, "ports", ())),
        }
        for process in app.processes
    ]
    status["ready"] = _status_url(_app_health_url(app, configured_url), timeout=0.08)
    status["listening"] = _port_listening(configured_url, timeout=0.04)
    status["running"] = status["listening"] or any(_process_running(app, process) for process in app.processes)
    status["stopped"] = processes
    stopped_count = sum(1 for process in processes if process.get("stopped"))
    _record_item_event(
        app.slug,
        "stop",
        ok=True,
        message=f"{stopped_count} process(es) stopped" if stopped_count else "Not running",
        details={"stopped": processes, "ready": status["ready"], "running": status["running"], "listening": status["listening"]},
    )
    status["history"] = _runtime_state(app.slug)
    with _STATUS_CACHE_LOCK:
        _STATUS_CACHE[app.slug] = (time.monotonic(), status)
    return status


def _stop_all_local_apps() -> dict[str, Any]:
    results = []
    for app in _catalog():
        results.append(_stop_app(app))
    with _STATUS_CACHE_LOCK:
        _STATUS_CACHE.clear()
    return {"stopped": results}


def _tail(path: Path, max_lines: int = 120) -> str:
    if not path.exists():
        return ""
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    return "\n".join(lines[-max_lines:])


def _logs(app: AppLauncher) -> str:
    parts = []
    launcher = _tail(_launcher_log(app))
    if launcher:
        parts.append(f"### launcher.log\n{launcher}")
    for process in app.processes:
        text = _tail(_log_file(app, process))
        if text:
            parts.append(f"### {process.name}.log\n{text}")
    return "\n\n".join(parts) or "No logs yet."


def _catalog() -> tuple[AppLauncher, ...]:
    return default_apps()


def _default_status(app: AppLauncher) -> dict[str, Any]:
    runtime_url = app.url
    runtime_health_url = _app_health_url(app, runtime_url)
    listening = False
    return {
        "name": app.name,
        "slug": app.slug,
        "url": runtime_url,
        "configured_url": app.url,
        "runtime_url": runtime_url,
        "health_url": runtime_health_url,
        "configured_health_url": _app_health_url(app, app.url),
        "note": app.note,
        "ready": False,
        "running": False,
        "listening": listening,
        "diagnostic": "",
        "suggestions": [],
        "processes": [],
        "history": _runtime_state(app.slug),
        "unchecked": True,
    }


def _app_activity(app: AppLauncher) -> dict[str, Any]:
    """Passive cards must not wake other servers or make them read Documents."""
    status = _default_status(app)
    managed = any(_pid_file_running(app, process) for process in app.processes)
    history = status["history"]
    endpoint = _url_host_port(app.url)
    # A listener alone does not prove that this is the registered app.
    other = bool(not managed and endpoint and endpoint[1] != 1 and _pids_for_port(endpoint[1]))
    status.update(passive=True, unchecked=False, running=managed, listening=other)
    if (not managed and not other and not history.get("last_launch_ok", True)
            and history.get("last_launch_at", 0) > history.get("last_stop_at", 0)):
        status["diagnostic"] = history.get("last_launch_diagnostic", "")
        status["suggestions"] = history.get("last_launch_suggestions", [])
    return status


def _cached_catalog_statuses() -> list[dict[str, Any]]:
    # Only the explicit bulk API uses this path. Avoid a thread per launcher.
    apps=list(_catalog())
    with _STATUS_CACHE_LOCK:
        cached=dict(_STATUS_CACHE)
    stale=[a for a in apps if a.slug not in cached or
           time.monotonic()-cached[a.slug][0]>=STATUS_CACHE_TTL_SECONDS]
    if stale and _CATALOG_REFRESH.acquire(blocking=False):
        def refresh():
            try:
                for app in stale:
                    try:
                        status=_app_status(app)
                    except (ValueError,OSError,subprocess.SubprocessError):
                        continue
                    with _STATUS_CACHE_LOCK:
                        _STATUS_CACHE[app.slug]=(time.monotonic(),status)
            finally:
                _CATALOG_REFRESH.release()
        threading.Thread(target=refresh,name='launcher-catalog',daemon=True).start()
    return [cached[a.slug][1] if a.slug in cached else _default_status(a) for a in apps]


def _static_link_status(link: StaticLink) -> dict[str, Any]:
    return {
        "name": link.name,
        "slug": link.slug,
        "url": link.url,
        "note": link.note,
        "ready": True,
        "running": False,
        "static": True,
        "processes": [],
        "history": _runtime_state(link.slug),
    }


def _launcher_items_statuses() -> list[dict[str, Any]]:
    return _cached_catalog_statuses() + [_static_link_status(link) for link in _static_links()]


def _launcher_registry_items() -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for app in _catalog():
        items.append(
            {
                "kind": "local_app",
                "name": app.name,
                "slug": app.slug,
                "url": app.url,
                "note": app.note,
                "group": _card_group(app.slug),
                "tags": list(_card_tags(app.slug)),
                "history": _runtime_state(app.slug),
                "setup": _app_setup_health(app),
                "versions": [dict(item) for item in _app_version_options(app.slug)],
                "default_version": _metadata('APP_DEFAULT_VERSIONS').get(app.slug, ""),
                "processes": [
                    {
                        "name": process.name,
                        "repo": str(process.repo),
                        "repo_exists": process.repo.exists(),
                        "command": process.command,
                        "delay_seconds": process.delay_seconds,
                        "ports": list(process.ports),
                    }
                    for process in app.processes
                ],
                "assets": _card_asset_summary(app.slug),
            }
        )
    for link in _static_links():
        items.append(
            {
                "kind": "static_link",
                "name": link.name,
                "slug": link.slug,
                "url": link.url,
                "note": link.note,
                "group": _card_group(link.slug),
                "tags": list(_card_tags(link.slug)),
                "history": _runtime_state(link.slug),
                "setup": _static_setup_health(link.slug),
                "processes": [],
                "assets": _card_asset_summary(link.slug),
            }
        )
    for tool in _placeholder_tools():
        items.append(
            {
                "kind": "planned",
                "name": tool.name,
                "slug": tool.slug,
                "url": "",
                "note": tool.note,
                "group": _card_group(tool.slug),
                "tags": list(_card_tags(tool.slug)),
                "history": _runtime_state(tool.slug),
                "setup": _static_setup_health(tool.slug),
                "processes": [],
                "assets": _card_asset_summary(tool.slug),
            }
        )
    return items


def _configured_asset_paths(slug: str) -> dict[str, str]:
    return {
        key: value
        for key, value in _metadata('CARD_ASSETS').get(slug, {}).items()
        if value and not value.startswith(("http://", "https://"))
    }


def _card_asset_summary(slug: str) -> dict[str, Any]:
    configured = _configured_asset_paths(slug)
    missing = sorted(path for path in configured.values() if not _asset_exists(path))
    return {
        "photo": _asset_url(_card_asset(slug, "photo")),
        "icon": _asset_url(_card_asset(slug, "icon")),
        "doc": _card_reference_url(slug, "doc"),
        "pdf": _card_reference_url(slug, "pdf"),
        "preview_images": [_asset_url(path) for path in _card_photo_assets(slug)],
        "configured_missing": missing,
    }


def _registry_validation(items: list[dict[str, Any]]) -> dict[str, list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    seen: dict[str, str] = {}
    for item in items:
        slug = str(item.get("slug", ""))
        if not slug:
            errors.append(f"{item.get('name', 'Unnamed item')}: missing slug")
            continue
        if slug in seen:
            errors.append(f"{slug}: duplicate slug used by {seen[slug]} and {item.get('kind', 'unknown')}")
        seen[slug] = str(item.get("kind", "unknown"))
    template_ids: set[str] = set()
    for template in PORTFOLIO_TEMPLATES:
        template_id = str(template.get("id", ""))
        if not template_id:
            errors.append("Portfolio template with missing id")
        elif template_id in template_ids:
            errors.append(f"{template_id}: duplicate portfolio template id")
        template_ids.add(template_id)
    ui_validation = _static_ui_asset_validation()
    errors.extend(ui_validation["errors"])
    warnings.extend(ui_validation["warnings"])
    return {"errors": sorted(errors), "warnings": sorted(warnings)}


def _startup_validation() -> dict[str, list[str]]:
    """Validate definitions and Studio assets before binding, without probing project folders."""
    items = [
        {"kind": kind, "name": item.name, "slug": item.slug}
        for kind, entries in (("local_app", _catalog()), ("static_link", _static_links()),
                              ("planned", _placeholder_tools()))
        for item in entries
    ]
    return _registry_validation(items)


def _project_studio_validation(items: list[dict[str, Any]]) -> dict[str, list[str]]:
    validation = _registry_validation(items)
    warnings = validation["warnings"]
    presentation = portfolio_copy(_user_catalog["metadata"])
    for item in items:
        slug = str(item.get("slug", ""))
        if not slug:
            continue
        if not _card_reference_url(slug, "doc"):
            warnings.append(f"{slug}: no Project Studio card README found in assets/docs")
        for missing in item.get("assets", {}).get("configured_missing", []):
            warnings.append(f"{slug}: configured asset missing: {missing}")
        if item.get("kind") in {"local_app", "static_link", "planned"}:
            preview_count = len(item.get("assets", {}).get("preview_images", []))
            if preview_count < 3:
                warnings.append(f"{slug}: only {preview_count} card/detail preview image(s) configured")
            if slug not in presentation:
                warnings.append(f"{slug}: no portfolio presentation copy configured")
        for process in item.get("processes", []):
            # Missing app repos should not prevent Project Studio itself from opening.
            # They are surfaced as per-app setup issues and launcher warnings instead.
            if not process.get("repo_exists"):
                warnings.append(f"{slug}/{process.get('name', 'process')}: missing repo {process.get('repo')}")
            if not process.get("command"):
                warnings.append(f"{slug}/{process.get('name', 'process')}: missing launch command")
            command = str(process.get("command") or "")
            for port in process.get("ports", []):
                if str(port) not in command:
                    warnings.append(f"{slug}/{process.get('name', 'process')}: port {port} is declared but not explicit in launch command")
    warnings.sort()
    return validation


def _static_ui_asset_validation() -> dict[str, list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    for relative_path in (*rendering.STYLESHEETS, *rendering.SCRIPTS):
        kind = Path(relative_path).suffix[1:]
        path = PROJECT_STUDIO_ASSETS / relative_path
        if not path.is_file():
            errors.append(f"Project Studio UI asset missing: {relative_path}")
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as exc:
            errors.append(f"Project Studio UI asset unreadable: {relative_path}: {exc}")
            continue
        if not text.strip():
            errors.append(f"Project Studio UI asset empty: {relative_path}")
            continue
        if relative_path.endswith(".css") and ("{{" in text or "}}" in text):
            errors.append(f"Project Studio UI asset still contains Python f-string braces: {relative_path}")
        if kind == "css":
            if text.count("{") != text.count("}"):
                errors.append(f"Project Studio CSS has unbalanced braces: {relative_path}")
        elif kind == "js":
            node = shutil.which("node",path=discovery.environment()["PATH"])
            if not node:
                warnings.append(f"Cannot parse-check {relative_path}: node is not on PATH")
                continue
            result = subprocess.run(
                [node, "--check", str(path)],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            if result.returncode != 0:
                errors.append(
                    f"Project Studio JavaScript parse failed for {relative_path}: "
                    f"{(result.stderr or result.stdout).strip()}"
                )
    return {"errors": errors, "warnings": warnings}


def _project_studio_manifest() -> dict[str, Any]:
    items = _launcher_registry_items()
    validation = _project_studio_validation(items)
    return {
        "name": "Project Studio",
        "server": {
            "default_host": "127.0.0.1",
            "default_port": 8765,
            "state_dir": str(UI_STATE_DIR),
            "asset_dir": str(PROJECT_STUDIO_ASSETS),
        },
        "counts": {
            "local_apps": sum(1 for item in items if item["kind"] == "local_app"),
            "static_links": sum(1 for item in items if item["kind"] == "static_link"),
            "planned": sum(1 for item in items if item["kind"] == "planned"),
            "portfolio_templates": len(PORTFOLIO_TEMPLATES),
            "errors": len(validation["errors"]),
            "warnings": len(validation["warnings"]),
        },
        "items": items,
        "portfolio": {
            "templates": list(PORTFOLIO_TEMPLATES),
            "defaults": PORTFOLIO_DEFAULT_SETTINGS,
        },
        "resource_policies": {
            "default": DEFAULT_RESOURCE_POLICY,
            "apps": _metadata('RESOURCE_POLICIES'),
        },
        "validation": validation,
    }


def _project_studio_setup_payload() -> dict[str, Any]:
    items = _launcher_registry_items()
    validation = _project_studio_validation(items)
    return {
        "ok": not validation["errors"],
        "counts": {
            "ready": sum(1 for item in items if item.get("setup", {}).get("ready")),
            "attention": sum(1 for item in items if not item.get("setup", {}).get("ready")),
            "errors": len(validation["errors"]),
            "warnings": len(validation["warnings"]),
        },
        "items": [
            {
                "kind": item.get("kind"),
                "slug": item.get("slug"),
                "name": item.get("name"),
                "setup": item.get("setup", {}),
                "history": item.get("history", {}),
            }
            for item in items
        ],
        "validation": validation,
    }


def _find_app(slug: str) -> AppLauncher | None:
    return next((app for app in _catalog() if app.slug == slug), None)


def _find_static_link(slug: str) -> StaticLink | None:
    return next((link for link in _static_links() if link.slug == slug), None)


@lru_cache(maxsize=1)
def _revision_for_file(signature):
    return discovery.digest(catalog())


def _catalog_revision():
    try:
        st=discovery.catalog_path().stat()
        signature=(st.st_ino,st.st_mtime_ns,st.st_size)
    except FileNotFoundError:
        signature=None
    return _revision_for_file(signature)


def _reload_catalog():
    global _user_catalog, PORTFOLIO_COPY
    # Serialize reads as well as publication so a slow older read cannot win.
    with _CATALOG_LOCK:
        current = catalog()
        if current == _user_catalog:
            return
        presentation = deployments.presentation(current['metadata'])
        with _STATUS_CACHE_LOCK:
            _user_catalog = current
            PORTFOLIO_COPY = presentation
            _STATUS_CACHE.clear()


def _media_root():
    return preview_root()


def _media_stamp():
    # Poll the publisher's private receipt, never the gallery in Documents.
    try:
        media = discovery.catalog_path().with_name('media-revision.json').stat().st_mtime_ns
    except OSError:
        media = 0
    launches = deployments.stamp()
    return f'{media}-{launches}' if launches else str(media)


def _gallery_details():
    """Read presentation defaults only when artwork or details are requested."""
    registered = {item["slug"] for kind in ("apps", "links", "planned") for item in _user_catalog[kind]}
    try:
        with os.scandir(_media_root()) as entries:
            folders = {entry.name for entry in entries
                       if entry.name in registered and entry.is_dir(follow_symlinks=False)}
    except OSError:
        folders = set()
    copy = portfolio_copy(_user_catalog["metadata"], root=_media_root())
    return {slug: dict(curated=slug in folders, **{
        key: copy[slug][key] for key in ("headline", "summary", "description", "role")
        if isinstance(copy.get(slug, {}).get(key), str) and copy[slug][key]
    }) for slug in registered}


def _project_covers():
    """Only Portfolio needs the mapping from gallery manifests to whole projects."""
    from app.checks import _media_index
    from app.profiles import project_entries
    try:
        entries = project_entries(project_directory.read_state(), _user_catalog["apps"], media=_media_index(_media_root())[1])
        return {row["slug"]: row["coverId"] for row in entries if row.get("coverId")}
    except (OSError, ValueError, KeyError):
        return {}


def _media_file(slug, name):
    if not re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,99}',slug) or name not in ('card.jpg','cover.jpg'):
        return None
    if not any(item['slug']==slug for group in ('apps','links','planned') for item in _user_catalog[group]):
        # Non-app projects may only serve a cover explicitly tied to a registered identity.
        if name != 'cover.jpg':
            return None
        from app.checks import _read_json
        try:
            meta=_read_json(_media_root()/slug/'media.json')
            if meta.get('id')!=slug or meta.get('project') not in project_directory.read_state().get('projects',{}):
                return None
        except (OSError,ValueError,RuntimeError,TypeError):
            return None
    path=_media_root()/slug/name
    try:
        if path.resolve()==path and path.is_file() and path.stat().st_size<=5_000_000:
            return path
    except (OSError,RuntimeError):
        pass
    return None


def _asset_path(relative):
    # User media may override images/docs, never application JavaScript or CSS.
    roots = [PROJECT_STUDIO_ASSETS]
    if Path(relative).parts and Path(relative).parts[0] in MEDIA:
        roots.insert(0, state_root() / 'media')
    for root in roots:
        path = (root / relative).resolve()
        if root.resolve() in path.parents and path.is_file():
            return path
    return None

def _asset_url(relative_path: str | None) -> str:
    if not relative_path:
        return ""
    return f"/project-studio-assets/{relative_path}"


def _asset_or_external_url(value: str | None) -> str:
    if not value:
        return ""
    if value.startswith(("http://", "https://")):
        return value
    return _asset_url(value) if _asset_exists(value) else ""


def _asset_exists(relative_path: str | None) -> bool:
    if not relative_path:
        return False
    try:
        return _asset_path(relative_path) is not None
    except OSError:
        return False


def _card_asset(slug: str, key: str) -> str:
    if key == "photo":
        extracted = f"screenshots/{slug}.jpg"
        if _asset_exists(extracted):
            return extracted
    value = _metadata('CARD_ASSETS').get(slug, {}).get(key, "")
    return value if _asset_exists(value) else ""


def _card_reference_url(slug: str, key: str) -> str:
    configured = _metadata('CARD_ASSETS').get(slug, {}).get(key, "")
    if configured:
        url = _asset_or_external_url(configured)
        if url:
            return url
    if key == "doc":
        default_doc = f"docs/{slug}.md"
        return _asset_url(default_doc) if _asset_exists(default_doc) else ""
    if key == "pdf":
        default_pdf = f"docs/{slug}.pdf"
        return _asset_url(default_pdf) if _asset_exists(default_pdf) else ""
    return ""


def _card_photo_assets(slug: str) -> list[str]:
    selected: list[str] = []

    def add(relative_path: str | None) -> None:
        if relative_path and _asset_exists(relative_path) and relative_path not in selected:
            selected.append(relative_path)

    def add_matches(folder: str, pattern: str) -> None:
        for root in (state_root() / 'media', PROJECT_STUDIO_ASSETS):
            for path in sorted((root / folder).glob(pattern)):
                if path.is_file():
                    add(str(path.relative_to(root)))

    # Keep visual previews tied to the app slug. Do not backfill with unrelated
    # app photos, because that makes cards and detail modals look misassigned.
    for extension in ("jpg", "jpeg", "png", "webp", "svg"):
        add(f"screenshots/{slug}.{extension}")
        add_matches("screenshots", f"{slug}-*.{extension}")
        add_matches("photos", f"{slug}-*.{extension}")

    for viewport in ("desktop", "tablet", "mobile"):
        add(f"portfolio-screenshots/{slug}/{viewport}.png")

    add(_metadata('CARD_ASSETS').get(slug, {}).get("photo", ""))
    return selected[:4]


def _card_group(slug: str) -> dict[str, str]:
    for kind in ('apps', 'links', 'planned'):
        for item in _user_catalog[kind]:
            if item['slug'] == slug and 'category' in item:
                label = item['category'].strip()
                return {"category": 'custom:' + label if label else 'other',
                        "agency": "none", "label": label or 'Uncategorized'}
    for item in deployments.extra_links(_user_catalog):
        if item['slug'] == slug:
            label = item['category'] or 'Other'
            return dict(category='custom:' + label, agency='none', label=label)
    return _metadata('CARD_GROUPS').get(slug, {"category": "other", "agency": "none", "label": "Uncategorized"})


def _asset_url_versioned(relative_path: str) -> str:
    path = _asset_path(relative_path)
    try:
        version = path.stat().st_mtime_ns
    except (OSError, AttributeError):
        version = int(time.time())
    return f"/project-studio-assets/{relative_path}?v={version}"


PORTFOLIO_TEMPLATES: tuple[dict[str, str], ...] = (
    {
        "id": "cinematic",
        "name": "Cinematic Hero Wall",
        "description": "Dramatic hero composition with oversized product imagery and film-title pacing.",
        "icon": "◐",
    },
    {
        "id": "editorial",
        "name": "Editorial Case Study",
        "description": "Magazine-like case studies with story rhythm, pull quotes, and warm spacing.",
        "icon": "¶",
    },
    {
        "id": "device-grid",
        "name": "Device Showcase Grid",
        "description": "Launch-page cards pairing desktop, tablet, and mobile previews.",
        "icon": "▦",
    },
    {
        "id": "glass-system",
        "name": "Floating Glass System",
        "description": "Layered translucent cards for a premium command-center feel.",
        "icon": "◇",
    },
    {
        "id": "brutalist",
        "name": "Brutalist Product Index",
        "description": "Sharp borders, dense metadata, strong numbering, and archive confidence.",
        "icon": "▣",
    },
    {
        "id": "investor",
        "name": "Investor Deck Mode",
        "description": "Slide-style product opportunity pages with problem, solution, and traction.",
        "icon": "↗",
    },
    {
        "id": "mobile-first",
        "name": "Mobile-First Showcase",
        "description": "Vertical phone-first rhythm with compact app-store style panels.",
        "icon": "▥",
    },
    {
        "id": "command-center",
        "name": "Desktop Command Center",
        "description": "Wide operational dashboards focused on desktop surfaces and capability panels.",
        "icon": "▤",
    },
    {
        "id": "gallery",
        "name": "Gallery / Museum Mode",
        "description": "Quiet exhibit pacing, large imagery, plaques, captions, and cinematic spacing.",
        "icon": "□",
    },
    {
        "id": "agency",
        "name": "Agency Portfolio Homepage",
        "description": "Polished studio homepage with selected work, capabilities, and contact footer.",
        "icon": "✦",
    },
)


PORTFOLIO_DEFAULT_SETTINGS: dict[str, Any] = {
    "title": "Project Studio Portfolio",
    "subtitle": "Working interfaces, operational systems, and decision tools.",
    "studioName": "Project Studio",
    "intro": (
        "A local-first command surface for tools, prototypes, and operational systems. "
        "Each project is presented as a working interface, not a static presentation."
    ),
    "footerText": "Available for structured product, data, and decision-support work.",
    "template": "cinematic",
    "featuredSlug": "",
    "ordering": "priority",
    "showMetadata": True,
    "showMetrics": True,
    "showTechStack": True,
    "showDescriptions": True,
    "showTags": True,
    "density": "standard",
    "themeMode": "dark",
    "accentPalette": "cyan-emerald",
    "backgroundStyle": "cinematic-dark",
    "typographyScale": "standard",
    "radiusScale": "soft",
    "screenshotFrameStyle": "browser",
    "animationLevel": "subtle",
    "imageShadowIntensity": "strong",
    "pageWidth": "wide",
    "hiddenProjects": [],
    "projectTemplates": {},
    "projectOverrides": {},
}


PORTFOLIO_COPY = deployments.presentation(_user_catalog["metadata"])


def _portfolio_screenshot(slug: str, kind: str) -> str:
    explicit = f"portfolio-screenshots/{slug}/{kind}.png"
    if _asset_exists(explicit):
        return _asset_url(explicit)
    if kind == "desktop":
        extracted = f"screenshots/{slug}.jpg"
        if _asset_exists(extracted):
            return _asset_url(extracted)
    return ""


def _portfolio_project(
    *,
    slug: str,
    name: str,
    note: str,
    kind: str,
    order: int,
    live_url: str = "",
    repository_path: str = "",
    planned: bool = False,
) -> dict[str, Any]:
    group = _card_group(slug)
    copy = PORTFOLIO_COPY.get(slug, {})
    accent = copy.get("accent") or "#6ee7d8"
    screenshots = {
        "desktop": _portfolio_screenshot(slug, "desktop"),
        "mobile": _portfolio_screenshot(slug, "mobile"),
        "tablet": _portfolio_screenshot(slug, "tablet"),
    }
    preview_images = [_asset_url(path) for path in _card_photo_assets(slug)]
    status = "Planned" if planned else ("Hosted" if kind == "External link" else "Local app")
    return {
        "id": slug,
        "slug": slug,
        "name": name,
        "headline": copy.get("headline") or "",
        "summary": copy.get("summary") or note or "",
        "description": copy.get("description") or "",
        "category": group["label"],
        "status": copy.get("status") or status,
        "role": copy.get("role") or "",
        "techStack": copy.get("techStack") or [],
        "year": str(copy.get("year") or ""),
        "keyFeatures": copy.get("features") or [],
        "impactMetrics": copy.get("metrics") or [],
        "screenshots": screenshots,
        "previewImages": preview_images,
        "accentColor": accent,
        "themeMode": copy.get("themeMode") or "dark",
        "client": copy.get("client") or "",
        "tags": copy.get("tags") or [group["label"], kind, "Project Studio"],
        "featured": bool(copy.get("featured", False)),
        "displayPriority": int(copy.get("priority") or (order + 20)),
        "liveUrl": live_url,
        "repositoryPath": repository_path,
        "kind": kind,
        "disabled": planned,
    }


def _portfolio_payload(apps, links, tools) -> dict[str, Any]:
    projects: list[dict[str, Any]] = []
    for index, app in enumerate(apps):
        repository_path = str(app.processes[0].repo) if app.processes else ""
        projects.append(
            _portfolio_project(
                slug=app.slug,
                name=app.name,
                note=app.note,
                kind="Local app",
                order=index,
                live_url=app.url,
                repository_path=repository_path,
            )
        )
    static_offset = len(projects)
    for index, link in enumerate(links):
        projects.append(
            _portfolio_project(
                slug=link.slug,
                name=link.name,
                note=link.note,
                kind="External link",
                order=static_offset + index,
                live_url=link.url,
            )
        )
    placeholder_offset = len(projects)
    for index, tool in enumerate(tools):
        projects.append(
            _portfolio_project(
                slug=tool.slug,
                name=tool.name,
                note=tool.note,
                kind="Planned",
                order=placeholder_offset + index,
                planned=True,
            )
        )
    from app.profiles import project_entries
    try:
        projects.extend(project_entries(project_directory.read_state(), _user_catalog['apps']))
    except (OSError, ValueError, KeyError):
        pass  # Keep the launcher usable when Directory needs repair.
    return {
        "templates": list(PORTFOLIO_TEMPLATES),
        "defaults": PORTFOLIO_DEFAULT_SETTINGS,
        "projects": projects,
    }


# Bind the running launcher once, including when invoked as __main__. Catalog
# reloads replace metadata, so request handlers and renderers need live values.
class Handler(StudioHandler):
    studio = sys.modules[__name__]


def _index_html(url="/"):
    # Page data, cards and the revision must refer to the same catalog.
    # Actual launch checks continue to read the latest registrations from disk.
    with _CATALOG_LOCK:
        return rendering._index_html(Handler.studio, url, apps_from_catalog(_user_catalog),
                                     _static_links(), _placeholder_tools())


_card_photos_html = partial(rendering._card_photos_html, Handler.studio)
_filter_tags = partial(rendering._filter_tags, Handler.studio)
_tag_sliders = partial(rendering._tag_sliders, Handler.studio)


def _logs_html(app: AppLauncher) -> str:
    return pages._logs_html(app, _logs(app))


def _folder_html(app: AppLauncher) -> str:
    folder = app.processes[0].repo if app.processes else REPO_ROOT
    try:
        subprocess.Popen(["open", str(folder)])
        message = f"Opened {folder} in Finder."
    except Exception as exc:
        message = f"Could not open {folder}: {exc}"
    return pages._folder_html(app, message)


def _port_ready(host: str, port: int) -> bool:
    # The index assembles live status and portfolio data, so it can exceed the
    # startup probe timeout. Health is intentionally cheap and avoids spawning
    # a duplicate server while the existing one is still rendering the page.
    return _status_url(f"http://{host}:{port}/healthz", timeout=0.5)


SERVER_META_FILE = "server.json"


def _code_signature() -> str:
    """Identify server code at launch, including added and removed modules."""
    if getattr(sys, 'frozen', False):
        # Bundled modules live in the executable, outside the source tree.
        stat = Path(sys.executable).stat()
        return f'frozen:{stat.st_ino}:{stat.st_size}:{stat.st_mtime_ns}'

    root = PROJECT_STUDIO_ROOT
    paths = [root / name for name in ('local_tools_launcher.py', 'studio_cli.py')]
    paths.extend(sorted((root / 'app').rglob('*.py')))
    digest = hashlib.sha256()
    for path in paths:
        if path.is_file() and not path.is_symlink():
            digest.update(os.fsencode(path.relative_to(root)) + b'\0')
            digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def _read_server_meta() -> dict[str, Any]:
    try:
        meta = json.loads((UI_STATE_DIR / SERVER_META_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        meta = {}
    if not isinstance(meta, dict):
        meta = {}
    if not isinstance(meta.get("pid"), int):
        # Servers started before this file existed only left a bare pid behind.
        meta["pid"] = _read_pid(UI_STATE_DIR / "server.pid")
    return meta


def _write_server_meta(url: str) -> None:
    payload = {
        "pid": os.getpid(),
        "url": url,
        "code_signature": _code_signature(),
        "started_at": time.time(),
    }
    try:
        atomic_json(UI_STATE_DIR / SERVER_META_FILE, payload)
    except OSError:
        pass


def _server_is_stale(meta: dict[str, Any]) -> bool:
    return meta.get("code_signature") != _code_signature()


def _replace_running_server(host: str, port: int, meta: dict[str, Any]) -> bool:
    """Stop a server still serving code older than the files on disk.

    Python caches modules at import, so an edited card registry is invisible until
    the process restarts. Quitting the app is not enough: the server is detached and
    a relaunch previously short-circuited on the healthy port.
    """
    pid = meta.get("pid")
    if not isinstance(pid, int) or pid == os.getpid() or not _pid_alive(pid):
        return False
    listeners = _pids_for_port(port)
    if listeners and pid not in listeners:
        # Something other than the recorded server owns the port. Never kill it.
        return False
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        return False
    deadline = time.monotonic() + 8.0
    while time.monotonic() < deadline:
        if not _pid_alive(pid):
            break
        time.sleep(0.2)
    else:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        if _can_bind_port(host, port):
            return True
        time.sleep(0.2)
    return _can_bind_port(host, port)


def _open_when_ready(url: str) -> None:
    def worker() -> None:
        deadline = time.time() + 15
        while time.time() < deadline:
            if _status_url(url, timeout=0.25):
                webbrowser.open(studio_auth.owner_url(url))
                return
            time.sleep(0.15)
        webbrowser.open(studio_auth.owner_url(url))

    threading.Thread(target=worker, daemon=True).start()


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the local multi-tool launcher UI.")
    parser.add_argument("--host", choices=("127.0.0.1","localhost"), default="127.0.0.1")
    from app.paths import default_port
    parser.add_argument("--port", type=int, default=default_port())
    parser.add_argument("--open", dest="open_browser", action="store_true", default=True)
    parser.add_argument("--no-open", dest="open_browser", action="store_false")
    parser.add_argument("--check", action="store_true", help="Validate app registry and exit.")
    parser.add_argument(
        "--restart",
        action="store_true",
        help="Stop an already-running Project Studio server and take over its port.",
    )
    args = parser.parse_args()

    if args.check:
        manifest = _project_studio_manifest()
        print(json.dumps(manifest, indent=2))
        return 1 if manifest["validation"]["errors"] else 0
    errors = _startup_validation()["errors"]
    if errors:
        print("Project Studio registry errors:", file=sys.stderr)
        for item in errors:
            print(f"  - {item}", file=sys.stderr)
        return 1

    UI_STATE_DIR.mkdir(parents=True, exist_ok=True)
    url = f"http://{args.host}:{args.port}/"
    if _port_ready(args.host, args.port):
        meta = _read_server_meta()
        if not (args.restart or _server_is_stale(meta)):
            if args.open_browser:
                webbrowser.open(studio_auth.owner_url(url))
            return 0
        if _replace_running_server(args.host, args.port, meta):
            print("Project Studio: replaced a server running older code.", flush=True)
        else:
            print(
                "Project Studio: a server is already running on "
                f"{args.host}:{args.port} and could not be replaced automatically. "
                "Stop it manually, then relaunch.",
                file=sys.stderr,
            )
            if args.open_browser:
                webbrowser.open(studio_auth.owner_url(url))
            return 0

    (UI_STATE_DIR / "server.pid").write_text(f"{os.getpid()}\n", encoding="utf-8")
    (UI_STATE_DIR / "server.url").write_text(f"{url}\n", encoding="utf-8")
    _write_server_meta(url)
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    studio_auth.initialize(server.server_port)
    if args.open_browser:
        _open_when_ready(url)
    print(f"Project Studio running at {url}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        pid_file = UI_STATE_DIR / "server.pid"
        try:
            if pid_file.exists() and pid_file.read_text(encoding="utf-8").strip() == str(os.getpid()):
                pid_file.unlink()
        except OSError:
            pass
        try:
            meta_file = UI_STATE_DIR / SERVER_META_FILE
            if meta_file.exists() and _read_server_meta().get("pid") == os.getpid():
                meta_file.unlink()
        except OSError:
            pass


if __name__ == "__main__":
    raise SystemExit(main())
