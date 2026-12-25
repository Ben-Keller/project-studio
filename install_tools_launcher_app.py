from __future__ import annotations

import argparse
import os
import plistlib
import shutil
import subprocess
import sys
from pathlib import Path

from app.launchers import IconTheme
from desktop.macos.icons import write_app_icon
from desktop.macos.legacy_templates import loading_page, native_launcher_source, swift_string


def repo_root() -> Path:
    return Path(__file__).resolve().parent


def python_bin() -> Path:
    for candidate in (
        Path("/usr/local/bin/python3"),
        Path("/Library/Frameworks/Python.framework/Versions/3.13/bin/python3"),
        Path("/opt/homebrew/bin/python3"),
        Path("/usr/bin/python3"),
    ):
        if candidate.exists():
            return candidate
    return Path(sys.executable)


def write_native_launcher(executable: Path, resources_dir: Path, root: Path, python: Path, launcher: Path) -> bool:
    swiftc = shutil.which("swiftc") or "/usr/bin/swiftc"
    if not Path(swiftc).exists():
        print("swiftc was not found. Install Xcode Command Line Tools to build the native launcher app.", file=sys.stderr)
        return False
    if not Path("/System/Library/Frameworks/WebKit.framework").exists():
        print("WebKit.framework was not found. The native launcher app requires macOS WebKit.", file=sys.stderr)
        return False
    source = resources_dir / "launcher.swift"
    module_cache = resources_dir / ".swift-module-cache"
    module_cache.mkdir(parents=True, exist_ok=True)
    source.write_text(native_launcher_source(root, python, launcher), encoding="utf-8")
    env = os.environ.copy()
    env["CLANG_MODULE_CACHE_PATH"] = str(module_cache)
    result = subprocess.run(
        [
            swiftc,
            str(source),
            "-o",
            str(executable),
            "-framework",
            "Cocoa",
            "-framework",
            "WebKit",
            "-module-cache-path",
            str(module_cache),
        ],
        capture_output=True,
        env=env,
        text=True,
    )
    if result.returncode != 0:
        print(result.stdout, file=sys.stderr)
        print(result.stderr, file=sys.stderr)
        return False
    executable.chmod(0o755)
    return True


def finalize_app_bundle(app: Path) -> None:
    def run_quietly(args: list[str]) -> None:
        subprocess.run(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)

    run_quietly(["/usr/bin/xattr", "-dr", "com.apple.quarantine", str(app)])
    run_quietly(["/usr/bin/xattr", "-dr", "com.apple.provenance", str(app)])
    run_quietly(["/usr/bin/codesign", "--force", "--deep", "--sign", "-", str(app)])
    lsregister = Path("/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister")
    if lsregister.exists():
        run_quietly([str(lsregister), "-f", str(app)])


def main() -> int:
    parser = argparse.ArgumentParser(description="Create the native macOS Project Studio wrapper app.")
    parser.add_argument("--desktop", type=Path, default=Path.home() / "Desktop", help="Folder where Project Studio.app should be written.")
    parser.add_argument("--check", action="store_true", help="Validate prerequisites without writing the app bundle.")
    args = parser.parse_args()

    root = repo_root()
    launcher = root / "local_tools_launcher.py"
    python = python_bin()
    swiftc = shutil.which("swiftc") or "/usr/bin/swiftc"
    webkit = Path("/System/Library/Frameworks/WebKit.framework")

    if args.check:
        checks = {
            "repo_root": root.exists(),
            "launcher_script": launcher.exists(),
            "python": python.exists(),
            "swiftc": Path(swiftc).exists(),
            "webkit": webkit.exists(),
        }
        for name, ok in checks.items():
            print(f"{'OK' if ok else 'MISSING'} {name}")
        return 0 if all(checks.values()) else 1

    if not launcher.exists():
        print(f"Launcher server not found: {launcher}", file=sys.stderr)
        return 1
    desktop = args.desktop.expanduser()
    if not desktop.exists():
        print(f"Desktop folder not found: {desktop}", file=sys.stderr)
        return 1

    legacy_app = desktop / "Local Tools Launcher.app"
    if legacy_app.exists():
        shutil.rmtree(legacy_app)

    app = desktop / "Project Studio.app"
    if app.exists():
        shutil.rmtree(app)

    macos_dir = app / "Contents" / "MacOS"
    resources_dir = app / "Contents" / "Resources"
    macos_dir.mkdir(parents=True)
    resources_dir.mkdir(parents=True)

    executable_name = "launcher"
    executable = macos_dir / executable_name
    loading = resources_dir / "loading.html"
    loading.write_text(loading_page(), encoding="utf-8")
    if not write_native_launcher(executable, resources_dir, root, python, launcher):
        return 1
    write_app_icon(resources_dir, IconTheme("PS", "#2f8ff0", "#101c35", "#74f4c7", "network"))

    plist = {
        "CFBundleDisplayName": "Project Studio",
        "CFBundleExecutable": executable_name,
        "CFBundleIconFile": "AppIcon",
        "CFBundleIdentifier": "org.undp.project-studio",
        "CFBundleName": "Project Studio",
        "CFBundlePackageType": "APPL",
        "CFBundleShortVersionString": "1.0",
        "CFBundleVersion": "1",
        "LSMinimumSystemVersion": "10.15",
        "NSDesktopFolderUsageDescription": "Project Studio opens local development tools from your project folders.",
        "NSDocumentsFolderUsageDescription": "Project Studio starts local development tools stored in your Documents folder.",
        "NSDownloadsFolderUsageDescription": "Project Studio may open downloaded local project assets when launching tools.",
    }
    with (app / "Contents" / "Info.plist").open("wb") as fh:
        plistlib.dump(plist, fh)
    finalize_app_bundle(app)

    print(f"Created wrapper launcher app: {app}")
    print("Double-click Project Studio, then drag it to the Dock if you want it pinned.")
    print(f"Server logs: {root / 'outputs' / 'launcher-ui' / 'server.log'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
