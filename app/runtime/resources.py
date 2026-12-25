"""Compute resource summaries from one process snapshot per request."""
from __future__ import annotations

from collections.abc import Callable, Iterable
from pathlib import Path
import subprocess
from typing import Any

from app.launchers import AppLauncher, LaunchProcess
from .processes import process_port_pids, read_pid

PidFile = Callable[[AppLauncher, LaunchProcess], Path]


def _parse_etime_seconds(value: str) -> int:
    value = value.strip()
    if not value:
        return 0
    days = 0
    if "-" in value:
        day_text, value = value.split("-", 1)
        try:
            days = int(day_text)
        except ValueError:
            days = 0
    parts = [int(part) for part in value.split(":") if part.isdigit()]
    if len(parts) == 3:
        hours, minutes, seconds = parts
    elif len(parts) == 2:
        hours, minutes, seconds = 0, parts[0], parts[1]
    elif len(parts) == 1:
        hours, minutes, seconds = 0, 0, parts[0]
    else:
        hours, minutes, seconds = 0, 0, 0
    return days * 86400 + hours * 3600 + minutes * 60 + seconds


def _process_resource_snapshot() -> dict[int, dict[str, Any]]:
    try:
        result = subprocess.run(
            ["/bin/ps", "-axo", "pid=,ppid=,%cpu=,rss=,etime=,command="],
            capture_output=True,
            text=True,
            timeout=1.0,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return {}
    if result.returncode not in {0, 1}:
        return {}
    rows: dict[int, dict[str, Any]] = {}
    for line in result.stdout.splitlines():
        parts = line.strip().split(None, 5)
        if len(parts) < 5:
            continue
        try:
            pid = int(parts[0])
            ppid = int(parts[1])
            cpu = float(parts[2])
            rss_kb = int(float(parts[3]))
        except ValueError:
            continue
        rows[pid] = {
            "pid": pid,
            "ppid": ppid,
            "cpu_percent": cpu,
            "rss_kb": rss_kb,
            "runtime_seconds": _parse_etime_seconds(parts[4]),
            "command": parts[5] if len(parts) > 5 else "",
        }
    return rows


def _descendant_pids(root_pids: set[int], process_rows: dict[int, dict[str, Any]]) -> set[int]:
    selected = {pid for pid in root_pids if pid in process_rows}
    changed = True
    while changed:
        changed = False
        for pid, row in process_rows.items():
            if pid in selected:
                continue
            if row.get("ppid") in selected:
                selected.add(pid)
                changed = True
    return selected


def _format_duration(seconds: int) -> str:
    seconds = max(0, int(seconds or 0))
    if seconds < 60:
        return f"{seconds}s"
    minutes = seconds // 60
    if minutes < 60:
        return f"{minutes}m"
    hours = minutes // 60
    if hours < 24:
        return f"{hours}h"
    days = hours // 24
    return f"{days}d"


def _resource_pressure_level(cpu_percent: float, memory_mb: float, runtime_seconds: int) -> str:
    if cpu_percent >= 50.0 or memory_mb >= 1500.0:
        return "high"
    if cpu_percent >= 15.0 or memory_mb >= 700.0 or runtime_seconds >= 4 * 3600:
        return "medium"
    return "low"


def _app_resource_item(
    app: AppLauncher,
    process_rows: dict[int, dict[str, Any]],
    pid_file: PidFile,
    policy: dict[str, Any],
) -> dict[str, Any]:
    root_pids: set[int] = set()
    for process in app.processes:
        pid = read_pid(pid_file(app, process))
        if pid:
            root_pids.add(pid)
        root_pids.update(process_port_pids(process))
    pids = _descendant_pids(root_pids, process_rows)
    rows = [process_rows[pid] for pid in sorted(pids) if pid in process_rows]
    cpu_percent = round(sum(float(row.get("cpu_percent", 0.0)) for row in rows), 1)
    memory_mb = round(sum(int(row.get("rss_kb", 0)) for row in rows) / 1024, 1)
    runtime_seconds = max((int(row.get("runtime_seconds", 0)) for row in rows), default=0)
    mode = str(policy.get("mode", "monitor"))
    return {
        "name": app.name,
        "slug": app.slug,
        "running": bool(rows),
        "pids": sorted(pids),
        "process_count": len(rows),
        "cpu_percent": cpu_percent,
        "memory_mb": memory_mb,
        "runtime_seconds": runtime_seconds,
        "runtime_label": _format_duration(runtime_seconds),
        "pressure_level": _resource_pressure_level(cpu_percent, memory_mb, runtime_seconds),
        "policy": {
            "mode": mode,
            "label": policy.get("label", "Protected workload" if mode == "protected" else "Local app"),
        },
        "protected": bool(rows and mode == "protected"),
        "stop_api": f"/api/apps/{app.slug}/stop",
    }


def advisor_payload(
    apps: Iterable[AppLauncher],
    pid_file: PidFile,
    policy_for: Callable[[str], dict[str, Any]],
) -> dict[str, Any]:
    process_rows = _process_resource_snapshot()
    items = [_app_resource_item(app, process_rows, pid_file, policy_for(app.slug)) for app in apps]
    running = [item for item in items if item["running"]]
    protected = [item for item in running if item["protected"]]
    items.sort(key=lambda item: (not item["running"], -item["cpu_percent"], -item["memory_mb"], item["name"]))
    return {
        "summary": {
            "running": len(running),
            "protected": len(protected),
            "cpu_percent": round(sum(item["cpu_percent"] for item in running), 1),
            "memory_mb": round(sum(item["memory_mb"] for item in running), 1),
        },
        "items": items,
    }
