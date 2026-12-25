"""Launcher definitions shared by Studio and the Desktop wrapper generators."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class LaunchProcess:
    name: str
    repo: Path
    command: str
    delay_seconds: float = 0.0
    ports: tuple[int, ...] = ()


@dataclass(frozen=True)
class IconTheme:
    glyph: str
    primary: str
    secondary: str
    accent: str
    motif: str


DEFAULT_ICON = IconTheme("APP", "#1f7fe5", "#10243a", "#7ce7ff", "network")


@dataclass(frozen=True)
class AppLauncher:
    name: str
    slug: str
    url: str
    processes: tuple[LaunchProcess, ...]
    health_url: str = ""
    note: str = ""
    icon: IconTheme = DEFAULT_ICON


def default_apps() -> tuple[AppLauncher, ...]:
    from app.registry import catalog
    return apps_from_catalog(catalog())


def apps_from_catalog(snapshot: dict) -> tuple[AppLauncher, ...]:
    from app.paths import resolved_command
    return tuple(AppLauncher(
        name=item['name'], slug=item['slug'], url=item['url'],
        health_url=item.get('health_url', ''), note=item.get('note', ''),
        icon=IconTheme(**item['icon']) if item.get('icon') else DEFAULT_ICON,
        processes=tuple(LaunchProcess(**{**p, 'repo': Path(p['repo']).expanduser(), 'command': resolved_command(p['command']),
            'ports': tuple(p.get('ports', ()))}) for p in item.get('processes', ()))
    ) for item in snapshot['apps'])
