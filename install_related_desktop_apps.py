from __future__ import annotations

import argparse
import json
import plistlib
import shutil
import shlex
import stat
import sys
from pathlib import Path
from textwrap import dedent

# Preserve these imports for callers of the original launcher module.
from app.launchers import (
    DEFAULT_ICON, AppLauncher, IconTheme, LaunchProcess, apps_from_catalog, default_apps,
)
from desktop.macos.icons import write_app_icon


LEGACY_APP_BUNDLE_NAMES: dict[str, tuple[str, ...]] = {
    "quechua-transcription": ("Quechua Transcription Pipeline.app", "Translator.app"),
    "unfccc-viz-engine": ("UNFCCC Viz Engine.app",),
}


def repo_root() -> Path:
    return Path(__file__).resolve().parent


def _html_escape(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&#39;")
    )


def loading_page(app: AppLauncher, state_dir: Path) -> str:
    process_lines = "".join(
        f"<li><span>{_html_escape(proc.name)}</span><code>{_html_escape(str(proc.repo))}</code></li>" for proc in app.processes
    )
    payload = json.dumps({"url": app.url, "name": app.name})
    return dedent(
        f"""
        <!doctype html>
        <html lang="en">
        <head>
          <meta charset="utf-8" />
          <meta name="viewport" content="width=device-width, initial-scale=1" />
          <title>Starting {_html_escape(app.name)}</title>
          <style>
            :root {{ color-scheme: dark; font-family: Avenir Next, Helvetica Neue, Helvetica, Arial, sans-serif; }}
            * {{ box-sizing: border-box; }}
            body {{
              min-height: 100vh;
              margin: 0;
              display: grid;
              place-items: center;
              color: #ecf7ff;
              background:
                radial-gradient(circle at 22% 18%, rgba(40, 156, 220, 0.28), transparent 30rem),
                radial-gradient(circle at 78% 72%, rgba(255, 172, 91, 0.18), transparent 34rem),
                linear-gradient(135deg, #051321 0%, #081d2b 58%, #0c1822 100%);
            }}
            .card {{
              width: min(680px, calc(100vw - 32px));
              padding: 32px;
              border: 1px solid rgba(151, 205, 230, 0.22);
              border-radius: 28px;
              background: rgba(7, 24, 37, 0.74);
              box-shadow: 0 24px 90px rgba(0, 0, 0, 0.38);
              backdrop-filter: blur(18px);
            }}
            .eyebrow {{ margin: 0 0 12px; color: #8fd6eb; font-size: 12px; letter-spacing: 0.18em; text-transform: uppercase; }}
            h1 {{ margin: 0; font-size: clamp(32px, 6vw, 56px); line-height: 0.96; letter-spacing: -0.055em; }}
            p {{ color: rgba(236, 247, 255, 0.72); line-height: 1.6; }}
            .bar {{ height: 8px; overflow: hidden; margin: 24px 0 18px; border-radius: 999px; background: rgba(255, 255, 255, 0.08); }}
            .bar::before {{
              content: "";
              display: block;
              width: 44%;
              height: 100%;
              border-radius: inherit;
              background: linear-gradient(90deg, #3dd4ef, #ffb56b, #69e8b4);
              animation: load 1.15s ease-in-out infinite alternate;
            }}
            @keyframes load {{ from {{ transform: translateX(-30%); }} to {{ transform: translateX(160%); }} }}
            ul {{ margin: 18px 0 0; padding: 0; list-style: none; display: grid; gap: 10px; }}
            li {{ display: flex; gap: 12px; align-items: baseline; justify-content: space-between; padding: 10px 12px; border-radius: 14px; background: rgba(255, 255, 255, 0.055); }}
            li span {{ color: rgba(255, 255, 255, 0.86); font-weight: 700; }}
            code {{ color: rgba(203, 227, 238, 0.7); font-size: 12px; overflow-wrap: anywhere; }}
            .status {{ margin-top: 18px; color: #c6f4ff; font-weight: 700; }}
            .hint {{ font-size: 13px; color: rgba(236, 247, 255, 0.55); }}
          </style>
        </head>
        <body>
          <main class="card">
            <p class="eyebrow">Local launcher</p>
            <h1>Starting {_html_escape(app.name)}</h1>
            <p>{_html_escape(app.note or 'The app is starting from its live local project folder. This page will open the app automatically once the server is ready.')}</p>
            <div class="bar" aria-hidden="true"></div>
            <div class="status" id="status">Checking local server...</div>
            <p class="hint">Logs: <code>{_html_escape(str(state_dir))}</code></p>
            <ul>{process_lines}</ul>
          </main>
          <script>
            const app = {payload};
            const statusEl = document.getElementById('status');
            let checks = 0;
            async function check() {{
              checks += 1;
              statusEl.textContent = `Waiting for ${{app.name}} (${{checks}})...`;
              try {{
                await fetch(app.url, {{ mode: 'no-cors', cache: 'no-store' }});
                window.location.replace(app.url);
              }} catch (error) {{
                setTimeout(check, checks < 80 ? 900 : 1800);
              }}
            }}
            check();
          </script>
        </body>
        </html>
        """
    ).strip() + "\n"


def app_script(app: AppLauncher, state_dir: Path) -> str:
    lines = [
        "#!/usr/bin/env bash",
        "set -euo pipefail",
        'export PATH="/opt/homebrew/opt/node@22/bin:/opt/homebrew/bin:/usr/local/bin:/Library/Frameworks/Python.framework/Versions/3.13/bin:/Library/Frameworks/Python.framework/Versions/3.11/bin:/usr/bin:/bin:/usr/sbin:/sbin:${PATH:-}"',
        'SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"',
        'RESOURCES_DIR="$(cd "${SCRIPT_DIR}/../Resources" && pwd)"',
        f"STATE_DIR={shlex.quote(str(state_dir))}",
        f"APP_URL={shlex.quote(app.url)}",
        'mkdir -p "${STATE_DIR}"',
        'touch "${STATE_DIR}/launcher.log"',
        'if /usr/bin/curl -fsS --max-time 1 "${APP_URL}" >/dev/null 2>&1; then',
        '  open "${APP_URL}"',
        '  exit 0',
        'fi',
        'RUNNING=0',
        'for PID_FILE in "${STATE_DIR}"/*.pid; do',
        '  [[ -e "${PID_FILE}" ]] || continue',
        '  PID="$(cat "${PID_FILE}" 2>/dev/null || true)"',
        '  if [[ "${PID}" =~ ^[0-9]+$ ]] && kill -0 "${PID}" 2>/dev/null; then',
        '    RUNNING=1',
        '  else',
        '    rm -f "${PID_FILE}"',
        '  fi',
        'done',
        'open "${RESOURCES_DIR}/loading.html"',
        'if [[ "${RUNNING}" == "1" ]]; then',
        '  exit 0',
        'fi',
        'echo "[$(date)] Starting local launcher processes" >> "${STATE_DIR}/launcher.log"',
    ]
    for proc in app.processes:
        repo = shlex.quote(str(proc.repo))
        command = shlex.quote(proc.command)
        proc_name = shlex.quote(proc.name)
        if proc.delay_seconds:
            lines.append(f"sleep {proc.delay_seconds:g}")
        lines.extend(
            [
                f"if [[ ! -d {repo} ]]; then",
                f"  echo \"Missing repo for {proc.name}: {proc.repo}\" >> \"${{STATE_DIR}}/launcher.log\"",
                "else",
                "  (",
                f"    cd {repo}",
                f"    echo \"[$(date)] Starting {proc.name}: {proc.command}\" >> \"${{STATE_DIR}}/{proc.name}.log\"",
                f"    nohup /bin/bash -c {command} >> \"${{STATE_DIR}}/{proc.name}.log\" 2>&1 &",
                f"    echo $! > \"${{STATE_DIR}}/{proc.name}.pid\"",
                "  )",
                "fi",
            ]
        )
    lines.extend(["exit 0", ""])
    return "\n".join(lines)


def validate(apps: tuple[AppLauncher, ...]) -> list[str]:
    messages: list[str] = []
    for app in apps:
        for proc in app.processes:
            if not proc.repo.exists():
                messages.append(f"Missing repo for {app.name}/{proc.name}: {proc.repo}")
    return messages


def create_app(app: AppLauncher, desktop: Path, root: Path) -> Path:
    for legacy_name in LEGACY_APP_BUNDLE_NAMES.get(app.slug, ()):
        legacy_path = desktop / legacy_name
        if legacy_path.exists():
            shutil.rmtree(legacy_path)
    app_path = desktop / f"{app.name}.app"
    if app_path.exists():
        shutil.rmtree(app_path)
    macos_dir = app_path / "Contents" / "MacOS"
    resources_dir = app_path / "Contents" / "Resources"
    macos_dir.mkdir(parents=True)
    resources_dir.mkdir(parents=True)

    state_dir = root / "outputs" / "launchers" / app.slug
    state_dir.mkdir(parents=True, exist_ok=True)
    executable_name = "launcher"
    executable = macos_dir / executable_name
    executable.write_text(app_script(app, state_dir), encoding="utf-8")
    executable.chmod(executable.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    write_app_icon(resources_dir, app.icon)
    (resources_dir / "loading.html").write_text(loading_page(app, state_dir), encoding="utf-8")

    plist = {
        "CFBundleDisplayName": app.name,
        "CFBundleExecutable": executable_name,
        "CFBundleIconFile": "AppIcon",
        "CFBundleIdentifier": f"org.undp.local-launcher.{app.slug}",
        "CFBundleName": app.name,
        "CFBundlePackageType": "APPL",
        "CFBundleShortVersionString": "1.0",
        "CFBundleVersion": "1",
        "LSBackgroundOnly": True,
        "LSMinimumSystemVersion": "10.15",
        "NSDesktopFolderUsageDescription": f"{app.name} opens local development files from your project folders.",
        "NSDocumentsFolderUsageDescription": f"{app.name} starts a local development tool stored in your Documents folder.",
        "NSDownloadsFolderUsageDescription": f"{app.name} may open downloaded local project assets when launching.",
    }
    with (app_path / "Contents" / "Info.plist").open("wb") as fh:
        plistlib.dump(plist, fh)
    return app_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Create macOS desktop launchers for Project Studio related tools.")
    parser.add_argument("--desktop", type=Path, default=Path.home() / "Desktop", help="Folder where .app bundles should be written.")
    parser.add_argument("--check", action="store_true", help="Validate configured app repositories and print the catalog without writing .app bundles.")
    parser.add_argument("--only", action="append", default=[], help="Only validate or create the launcher with this slug. Repeat for multiple launchers.")
    args = parser.parse_args()

    root = repo_root()
    desktop = args.desktop.expanduser()

    apps = default_apps()
    if args.only:
        wanted = set(args.only)
        apps = tuple(app for app in apps if app.slug in wanted)
        missing_slugs = sorted(wanted - {app.slug for app in apps})
        if missing_slugs:
            print(f"Unknown launcher slug(s): {', '.join(missing_slugs)}", file=sys.stderr)
            return 2
    missing = validate(apps)
    if args.check:
        print(f"Configured launchers: {len(apps)}")
        for app in apps:
            ports = sorted({port for process in app.processes for port in process.ports})
            print(f"- {app.name} ({app.slug}) -> {app.url}" + (f" ports={','.join(map(str, ports))}" if ports else ""))
        if missing:
            print("\nMissing repo folders:", file=sys.stderr)
            for message in missing:
                print(f"  - {message}", file=sys.stderr)
            return 1
        print("\nAll configured launcher repositories exist.")
        return 0

    if not desktop.exists():
        print(f"Desktop folder not found: {desktop}", file=sys.stderr)
        return 1

    if missing:
        print("Cannot create all launchers because these repo folders are missing:", file=sys.stderr)
        for message in missing:
            print(f"  - {message}", file=sys.stderr)
        return 1

    created = [create_app(app, desktop, root) for app in apps]
    print("Created desktop app launchers:")
    for path in created:
        print(f"  - {path}")
    print(f"Logs and PID files are written under: {root / 'outputs' / 'launchers'}")
    print("Each launcher points at the live local repo folder, so code updates are picked up on the next launch/reload.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
