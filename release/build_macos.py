#!/usr/bin/env python3
"""Build an Apple Silicon preview. Never modifies the installed desktop app."""
import argparse
import os
import platform
import plistlib
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
VERSION = '0.5.6'
sys.path.insert(0, str(ROOT))

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--dmg', action='store_true')
    parser.add_argument('--output',type=Path)
    args = parser.parse_args()
    if sys.platform != 'darwin' or platform.machine() != 'arm64':
        parser.error('Build on Apple Silicon macOS; Intel builds are not supported')
    output = args.output.resolve() if args.output else ROOT / 'release/build'
    output.mkdir(parents=True, exist_ok=args.output is None)
    with tempfile.TemporaryDirectory(prefix='macos-build-', dir=output) as folder:
        build = Path(folder)
        build_preview(build, args.dmg)
        app = output / 'Project Studio.app'
        if app.exists():
            shutil.rmtree(app)
        (build / app.name).rename(app)
        if args.dmg:
            archive = f'Project-Studio-{VERSION}-macOS-arm64-preview.dmg'
            (build / archive).replace(output / archive)
    print(f'Built {app}. Local preview only: ad-hoc signed, not notarized.')


def build_preview(build, make_dmg):
    from dependencies import sparkle, notices

    env = os.environ.copy()
    for key,folder in [('PYINSTALLER_CONFIG_DIR','pyinstaller-cache'),
                       ('CLANG_MODULE_CACHE_PATH','clang-cache'),
                       ('SWIFT_MODULECACHE_PATH','swift-cache')]:
        env[key] = str(build/folder)
    framework = sparkle(build/'sparkle')
    app = build / 'Project Studio.app'
    resources = app/'Contents/Resources'; macos = app/'Contents/MacOS'
    resources.mkdir(parents=True); macos.mkdir()
    command = [sys.executable, '-m', 'PyInstaller', '--noconfirm', '--clean', '--name', 'studio', '--onedir',
               '--target-architecture', 'arm64', '--paths', str(ROOT), '--distpath', str(build/'frozen'),
               '--workpath', str(build/'work'), '--specpath', str(build)]
    for name in ('assets','integrations'):
        # Only public text UI files enter the bundle, never the personal photo library.
        stage = build/'resources'/name
        if stage.exists(): shutil.rmtree(stage)
        stage.mkdir(parents=True)
        from export_source import copy_public
        copy_public(stage.parent,name)
        from check_source import check
        if check(stage):raise SystemExit('Unexpected private or generated bundle resource')
        command += ['--add-data', f'{stage}:{name}']
    command += [str(ROOT/'release/entry.py')]
    subprocess.run(command,check=True,cwd=ROOT,env=env)
    shutil.copytree(build/'frozen/studio',resources/'runtime')
    frameworks = app/'Contents/Frameworks'; frameworks.mkdir()
    shutil.copytree(framework/'Sparkle.framework',frameworks/'Sparkle.framework',symlinks=True)
    notices(resources/'Licenses',framework)
    subprocess.run(['swiftc','-F',str(framework),'-framework','Sparkle','-Xlinker','-rpath','-Xlinker','@executable_path/../Frameworks','-O','-target','arm64-apple-macosx13.0','-framework','Cocoa','-framework','WebKit',str(ROOT/'desktop/macos/main.swift'),'-o',str(macos/'ProjectStudio')],check=True,env=env)
    helpers=app/'Contents/Helpers'
    helpers.mkdir()
    subprocess.run(['swiftc','-framework','PDFKit','-O','-target','arm64-apple-macosx13.0',str(ROOT/'desktop/macos/pdf.swift'),'-o',str(helpers/'studio-pdf')],check=True,env=env)
    subprocess.run(['clang','-O2','-target','arm64-apple-macosx13.0',str(ROOT/'desktop/macos/cli.c'),'-o',str(macos/'studio')],check=True,env=env)
    from app.launchers import IconTheme
    from desktop.macos.icons import write_app_icon
    write_app_icon(resources, IconTheme('PS','#2f8ff0','#101c35','#74f4c7','network'))
    with (app/'Contents/Info.plist').open('wb') as file:
        plistlib.dump({'CFBundleName':'Project Studio','CFBundleDisplayName':'Project Studio',
            'CFBundleIdentifier':'io.github.ben-keller.project-studio','CFBundleExecutable':'ProjectStudio',
            'CFBundlePackageType':'APPL','CFBundleIconFile':'AppIcon','CFBundleVersion':'25',
            'SUFeedURL':'https://ben-keller.github.io/project-studio/appcast.xml',
            'SUPublicEDKey':(ROOT/'release/update-public-key.txt').read_text().strip(),
            'SUEnableAutomaticChecks':False, 'SUAutomaticallyUpdate':False,
            'CFBundleShortVersionString':VERSION,'LSMinimumSystemVersion':'13.0',
            'NSDocumentsFolderUsageDescription':'Open project folders you register with Project Studio.'},file)
    subprocess.run(['codesign','--force','--deep','--sign','-',str(app)],check=True)
    subprocess.run(['codesign','--verify','--deep','--strict',str(app)],check=True)
    if make_dmg:
        dmg = build/f'Project-Studio-{VERSION}-macOS-arm64-preview.dmg'
        stage=build/'dmg'; stage.mkdir()
        shutil.copytree(app,stage/app.name,symlinks=True)
        (stage/'Applications').symlink_to('/Applications')
        subprocess.run(['hdiutil','create','-volname','Project Studio Preview','-srcfolder',str(stage),'-ov','-format','UDZO',str(dmg)],check=True)

if __name__ == '__main__': main()
