#!/usr/bin/env python3
"""Create the public source tree from an explicit allowlist, without local history."""
from pathlib import Path
import argparse
import shutil

ROOT = Path(__file__).resolve().parents[1]
FILES = '''
.github/workflows/check.yml
.github/workflows/pages.yml
.gitignore
LICENSE
README.md
app/__init__.py
app/auth.py
app/checks.py
app/check_response.py
app/check_history.py
app/discovery.py
app/profiles.py
app/project_hub.py
app/check_launch.py
app/cli.py
app/credential_triage.py
app/credentials.py
app/launchers.py
app/deployments.py
app/dev_access.py
app/directory.py
app/deliverables.py
app/server/__init__.py
app/server/pages.py
app/server/rendering.py
app/server/responses.py
app/server/routes.py
app/storage.py
app/timesheets.py
app/migrate.py
app/navigation.py
app/paths.py
app/projects.py
app/registry.py
app/repair.py
app/runtime/__init__.py
app/runtime/ports.py
app/runtime/processes.py
app/runtime/resources.py
app/visual_activity.py
app/workspace.py
assets/credentials.css
assets/credentials.html
assets/credentials.js
assets/deliverables.html
assets/deliverables.js
assets/deliverables.css
assets/directory.html
assets/discovery.css
assets/discovery.html
assets/discovery.js
assets/project-hub.css
assets/project-hub.html
assets/project-hub.js
assets/profiles.js
assets/search.js
assets/directory.js
assets/docs/shared-credentials.md
assets/portfolio.css
assets/portfolio.js
assets/projects.js
assets/project-checks.css
assets/project-checks.html
assets/project-checks.js
assets/studio-auth.js
assets/studio-header.css
assets/studio-loading.css
assets/studio.css
assets/studio.js
assets/portfolio/panels.css
assets/portfolio/panels.js
assets/portfolio/preview.css
assets/studio/cards.css
assets/studio/cards.js
assets/studio/controls.js
assets/studio/details.css
assets/studio/details.js
assets/studio/dialogs.css
assets/studio/dialogs.js
assets/studio/drag.js
assets/studio/launch.js
assets/studio/layout.css
assets/studio/preferences.js
assets/studio/resources.js
assets/studio/state.js
assets/studio/targets.js
desktop/macos/cli.c
desktop/macos/icons.py
desktop/macos/legacy_templates.py
desktop/macos/main.swift
desktop/macos/pdf.swift
docs/App-Visuals.md
docs/Project-Workflow.md
docs/images/keys.png
docs/images/portfolio.png
docs/images/studio.png
docs/release/CHANGELOG.md
docs/release/OPERATIONS.md
docs/release/STATUS.md
examples/project.json
install_related_desktop_apps.py
install_tools_launcher_app.py
integrations/skills/project-studio/SKILL.md
local_tools_launcher.py
release/build_macos.py
release/check_source.py
release/dependencies.py
release/entry.py
release/export_source.py
release/gallery_cache.py
release/licenses/OpenSSL-LICENSE.txt
release/licenses/Python-third-party.html
release/prepare_update.py
release/requirements.txt
release/update-public-key.txt
scripts/project_media.py
scripts/capture_portfolio.py
scripts/capture_readme.cjs
scripts/extract_video_screenshots.py
site/appcast.xml
site/index.html
site/style.css
spa_static_server.py
static_site_server.py
studio_cli.py
tests/native_smoke.py
tests/release_browser.cjs
tests/hub_browser.cjs
tests/checks_browser.cjs
tests/discovery_browser.cjs
tests/test_discovery.py
tests/test_project_hub.py
tests/test_workflow.py
tests/test_credential_triage.py
tests/test_checks.py
tests/test_launcher_ports.py
tests/test_launcher_runtime.py
tests/test_local_profiles.py
tests/test_preview_launch.py
tests/test_phase1.py
tests/test_folder_identity.py
tests/test_navigation.py
tests/test_projects.py
tests/test_project_media.py
tests/test_release.py
tests/test_studio_auth.py
tests/test_studio_credentials.py
tests/test_studio_dev_access.py
tests/test_workspace.py
tests/test_storage.py
'''.split()

def copy_public(destination, folder=None):
    for name in FILES:
        relative=Path(name)
        if folder and relative.parts[0]!=folder:
            continue
        source=ROOT/relative
        if not source.is_file() or source.resolve()!=source:
            raise SystemExit('Missing or linked export input: '+name)
        target=destination/relative
        target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(source,target)

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,default=ROOT/'release/public-source');args=parser.parse_args()
    destination=args.output.resolve()
    if destination.exists(): raise SystemExit('Destination already exists; refusing to overwrite a publication tree')
    from tempfile import TemporaryDirectory
    from check_source import check
    destination.parent.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as tmp:
        stage=Path(tmp)/'source'
        copy_public(stage)
        problems=check(stage)
        if problems:
            for path,rule in problems:print(path,rule)
            raise SystemExit('Publication blocked')
        stage.rename(destination)
    print(destination)

if __name__ == '__main__':main()
