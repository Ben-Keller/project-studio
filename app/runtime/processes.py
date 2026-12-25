"""Inspect process ownership and manage local process lifetimes."""
from __future__ import annotations

import os
from pathlib import Path
import signal
import subprocess
import time
from typing import Any

from app.launchers import AppLauncher, LaunchProcess


def _pid_command(pid: int) -> str:
    try:
        result = subprocess.run(
            ["/bin/ps", "-p", str(pid), "-o", "command="],
            capture_output=True,
            text=True,
            timeout=0.35,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return result.stdout.strip()


def describe_port_owners(port: int) -> str:
    pids = pids_for_port(port)
    if not pids:
        return ""
    parts = []
    for pid in pids[:4]:
        command = _pid_command(pid)
        label = command.split(" ", 1)[0] if command else "process"
        parts.append(f"pid {pid} ({Path(label).name})")
    extra = f" and {len(pids) - 4} more" if len(pids) > 4 else ""
    return ", ".join(parts) + extra


def pid_alive(pid: int) -> bool:
    # Project Studio is the direct parent for managed shell processes. Reap an
    # exited child before probing it: a zombie still answers kill(pid, 0), which
    # otherwise makes a failed launch look permanently alive.
    try:
        reaped_pid, _ = os.waitpid(pid, os.WNOHANG)
    except (ChildProcessError, OSError):
        pass
    else:
        if reaped_pid == pid:
            return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _pid_group_id(pid: int) -> int | None:
    try:
        return os.getpgid(pid)
    except OSError:
        return None


def read_pid(path: Path) -> int | None:
    try:
        value = path.read_text(encoding="utf-8").strip()
        return int(value) if value else None
    except Exception:
        return None


def pids_for_port(port: int) -> list[int]:
    lsof = "/usr/sbin/lsof"
    if not Path(lsof).exists():
        return []
    try:
        result = subprocess.run(
            [lsof, "-nP", f"-tiTCP:{port}", "-sTCP:LISTEN"],
            capture_output=True,
            text=True,
            timeout=0.5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    if result.returncode not in {0, 1}:
        return []
    pids: list[int] = []
    for line in result.stdout.splitlines():
        try:
            pids.append(int(line.strip()))
        except ValueError:
            continue
    return pids


def process_port_pids(process: LaunchProcess) -> list[int]:
    pids: list[int] = []
    for port in getattr(process, "ports", ()):
        pids.extend(pids_for_port(port))
    return sorted(set(pid for pid in pids if pid_alive(pid)))


def _stop_target_pids(process: LaunchProcess, pid: int | None) -> list[int]:
    pids = set(process_port_pids(process))
    if pid:
        pids.add(pid)
    # Kill the group leader too; npm/Vite often exposes a child as the port owner.
    for item in list(pids):
        pgid = _pid_group_id(item)
        if pgid:
            pids.add(pgid)
    return sorted(item for item in pids if pid_alive(item))


def pid_file_running(path: Path) -> bool:
    pid = read_pid(path)
    if pid is None:
        return False
    if pid_alive(pid):
        return True
    try:
        path.unlink()
    except OSError:
        pass
    return False


def spawn(process: LaunchProcess, launch_args: list[str], env: dict[str, str], log_path: Path) -> subprocess.Popen:
    with log_path.open("a", encoding="utf-8") as log:
        log.write(f"\n[{time.strftime('%Y-%m-%d %H:%M:%S')}] Starting {process.name}: {process.command}\n")
        log.flush()
        return subprocess.Popen(
            launch_args,
            cwd=str(process.repo),
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )


def stop_for_restart(app: AppLauncher, managed: dict[tuple[str, str], subprocess.Popen]) -> float:
    """Validate every child before sending signals. Return the port release deadline."""
    children = []
    for process in app.processes:
        child = managed.get((app.slug, process.name))
        if child is None or child.poll() is not None or os.getpgid(child.pid) != child.pid:
            raise ValueError('Restart is available for apps started in this Studio session.')
        children.append(child)
    if not children:
        raise ValueError('No managed process to restart.')
    for child in reversed(children):
        os.killpg(child.pid, signal.SIGTERM)
    deadline = time.monotonic() + 5
    for child in children:
        child.wait(timeout=max(0, deadline - time.monotonic()))
    return deadline


def stop_process(process: LaunchProcess, pid_path: Path, launcher_log: Path) -> dict[str, Any]:
    pid = read_pid(pid_path)
    pids = _stop_target_pids(process, pid)
    result: dict[str, Any] = {"name": process.name, "pid": pid, "pids": pids, "stopped": False, "message": "Not running"}
    if not pids:
        return result

    def send(target_pid: int, sig: int) -> None:
        pgid = _pid_group_id(target_pid)
        try:
            if pgid:
                os.killpg(pgid, sig)
            else:
                os.kill(target_pid, sig)
        except ProcessLookupError:
            if pid_alive(target_pid):
                os.kill(target_pid, sig)
                return
            raise
        except OSError:
            os.kill(target_pid, sig)

    try:
        for target_pid in pids:
            if pid_alive(target_pid):
                send(target_pid, signal.SIGTERM)
        deadline = time.monotonic() + 1.5
        while time.monotonic() < deadline:
            if not process_port_pids(process) and all(not pid_alive(target_pid) for target_pid in pids):
                break
            time.sleep(0.08)
        for target_pid in pids:
            if pid_alive(target_pid):
                send(target_pid, signal.SIGKILL)
        for target_pid in process_port_pids(process):
            send(target_pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    except OSError as exc:
        result["message"] = f"Stop failed: {exc}"
    else:
        result["stopped"] = True
        result["message"] = "Stopped"

    try:
        pid_path.unlink()
    except OSError:
        pass
    with launcher_log.open("a", encoding="utf-8") as fh:
        fh.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] Stop {process.name} pids={pids}: {result['message']}\n")
    return result
