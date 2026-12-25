"""Authenticated HTTP entry points. The launcher binds its live services at startup."""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler
import json
import re
import subprocess
import time
from types import ModuleType
from typing import Any
from urllib.parse import parse_qs, urlparse

from app import auth as studio_auth, credentials as studio_credentials
from app import directory as project_directory, projects as discovery
from app.paths import state_root
from app.registry import catalog
from app.runtime import resources
from app.workspace import save_preferences
from . import pages
from .responses import _asset_response, _text_response


def _query_value(path: str, name: str, default: str = "") -> str:
    return parse_qs(urlparse(path).query).get(name, [default])[0].strip()


class StudioHandler(BaseHTTPRequestHandler):
    studio: ModuleType
    server_version = "ProjectStudio/1.0"

    def log_message(self, format: str, *args: Any) -> None:
        return

    def end_headers(self):
        headers = b''.join(getattr(self, '_headers_buffer', [])).lower()
        if b'content-security-policy:' not in headers:
            self.send_header('Content-Security-Policy', "frame-ancestors 'none'; base-uri 'self'")
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        super().end_headers()

    def do_GET(self) -> None:
        if studio_auth.protect(self):
            return
        if self.path.startswith('/api/visuals/'):
            match=re.fullmatch(r'/api/visuals/([^/]+)/(card|cover)\.jpg',self.path)
            file=self.studio._media_file(match[1],match[2]+'.jpg') if match else None
            try:
                data=file.read_bytes() if file else b''
            except OSError:
                data=b''
            if not data.startswith(b'\xff\xd8\xff'):
                self.studio._json_response(self,{'error':'No preview'},status=404)
                return
            self.send_response(200)
            self.send_header('Content-Type','image/jpeg')
            self.send_header('Cache-Control','private, no-store')
            self.send_header('Content-Length',str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if self.path == "/api/projects/revision":
            self.studio._json_response(self, {"revision": self.studio._catalog_revision(), "media": self.studio._media_stamp()})
            return
        self.studio._reload_catalog()
        self._dispatch_get()

    def _dispatch_get(self) -> None:
        if studio_credentials.handle(self):
            return
        path = urlparse(self.path).path
        if path == "/api/gallery/details":
            self.studio._json_response(self, self.studio._gallery_details())
            return
        if path == "/api/gallery/project-covers":
            self.studio._json_response(self, self.studio._project_covers())
            return
        if path in ("/directory", "/deliverables"):
            name = path[1:]
            if path == "/directory":
                view = parse_qs(urlparse(self.path).query).get("view", [""])[0]
                name = {"checks": "project-checks", "discover": "discovery", "project": "project-hub"}.get(view, name)
            template = (self.studio.PROJECT_STUDIO_ASSETS / (name + ".html")).read_text()
            page = pages.template_html(template, path)
            _text_response(self, page, content_type="text/html")
            return
        if path == "/" or path == "/index.html":
            _text_response(self, self.studio._index_html(self.path), content_type="text/html")
            return
        if path == "/healthz":
            self.studio._json_response(self, {"ok": True, "asset_dir": str(self.studio.PROJECT_STUDIO_ASSETS)})
            return
        if path == "/favicon.ico":
            _text_response(self, "", status=204, content_type="image/x-icon")
            return
        if path.startswith("/project-studio-assets/"):
            _asset_response(self, path.removeprefix("/project-studio-assets/"), self.studio._asset_path)
            return
        if path == "/api/projects/preview":
            try:
                slug=parse_qs(urlparse(self.path).query)['slug'][0]
                self.studio._json_response(self,discovery.preview(slug))
            except (KeyError,OSError,ValueError,TypeError,RuntimeError,AttributeError) as error:
                self.studio._json_response(self,{'error':str(error)},status=400)
            return
        if path == "/api/projects/manage":
            slug=parse_qs(urlparse(self.path).query).get('slug',[None])[0]
            self.studio._json_response(self, discovery.report(slug))
            return
        if path == "/api/apps":
            self.studio._json_response(self, {"apps": self.studio._launcher_items_statuses()})
            return
        if path == "/api/resources":
            self.studio._json_response(self, resources.advisor_payload(self.studio._catalog(), self.studio._pid_file, self.studio._resource_policy))
            return
        if path.startswith("/api/apps/") and path.endswith(("/status", "/activity")):
            slug = path.split("/")[3]
            app = self.studio._find_app(slug)
            if app is None:
                self.studio._json_response(self, {"error": "Unknown app"}, status=404)
                return
            self.studio._json_response(self, self.studio._app_activity(app) if path.endswith("/activity") else self.studio._app_status(app))
            return
        if path == "/api/project-studio/manifest":
            self.studio._json_response(self, self.studio._project_studio_manifest())
            return
        if path == "/api/project-studio/setup":
            self.studio._json_response(self, self.studio._project_studio_setup_payload())
            return
        self._dispatch_actions(path)

    def _dispatch_actions(self, path: str) -> None:
        if path == "/stop-all":
            result = self.studio._stop_all_local_apps()
            rows = [
                f"{item.get('name', item.get('slug', 'Tool'))}: "
                f"{sum(1 for process in item.get('stopped', []) if process.get('stopped'))} process(es) stopped"
                for item in result["stopped"]
            ]
            _text_response(
                self,
                pages._action_result_html("Stopped local apps", "All tracked local app processes were asked to stop.", rows),
                content_type="text/html",
            )
            return
        if path.startswith("/links/") and path.endswith("/open"):
            self._open_link(path.split("/")[2])
            return
        if path.startswith("/apps/") and path.endswith("/open"):
            self._open_app(path.split("/")[2])
            return
        if path.startswith("/apps/") and path.endswith("/logs"):
            slug = path.split("/")[2]
            app = self.studio._find_app(slug)
            if app is None:
                _text_response(self, "Unknown app", status=404)
                return
            _text_response(self, self.studio._logs_html(app), content_type="text/html")
            return
        if path.startswith("/apps/") and path.endswith("/folder"):
            slug = path.split("/")[2]
            app = self.studio._find_app(slug)
            if app is None:
                _text_response(self, "Unknown app", status=404)
                return
            _text_response(self, self.studio._folder_html(app), content_type="text/html")
            return
        if path.startswith("/apps/") and path.endswith("/stop"):
            slug = path.split("/")[2]
            app = self.studio._find_app(slug)
            if app is None:
                _text_response(self, "Unknown app", status=404)
                return
            status = self.studio._stop_app(app)
            rows = [f"{process['name']}: {process['message']}" for process in status.get("stopped", [])]
            _text_response(
                self,
                pages._action_result_html(f"Stopped {app.name}", "The local app was asked to stop.", rows),
                content_type="text/html",
            )
            return
        if path.startswith("/api/apps/") and path.endswith("/logs"):
            slug = path.split("/")[3]
            app = self.studio._find_app(slug)
            if app is None:
                _text_response(self, "Unknown app", status=404)
                return
            _text_response(self, self.studio._logs(app))
            return
        _text_response(self, "Not found", status=404)

    def _open_external(self, name: str, url: str, label: str) -> None:
        focus = self.studio._focus_existing_browser_tab(url)
        focused = bool(focus.get("focused"))
        if self.headers.get("X-Studio-Inline") == "1":
            self.studio._json_response(self, dict(ready=True, url=url, focused_existing_tab=focused))
            return
        page = pages._focused_tab_html(name, url, focus) if focused else pages.redirect_html(url, label)
        _text_response(self, page, content_type="text/html")

    def _open_link(self, slug: str) -> None:
        link = self.studio._find_static_link(slug)
        if link is None:
            _text_response(self, "Unknown link", status=404)
            return
        requested = _query_value(self.path, "version")
        if requested:
            version = self.studio._app_version_option(slug, requested)
            if not version or version['id'] != requested:
                self.studio._json_response(self, {'error': 'Launch destination changed. Refresh Studio.'}, status=409)
                return
            if version.get('mode') == 'external':
                from dataclasses import replace
                link = replace(link, url=version['endpoint'])
        self.studio._record_item_event(
            link.slug,
            "open",
            ok=True,
            message="opened hosted/static link",
        )
        self._open_external(link.name, link.url, "website")

    def _open_app(self, slug: str) -> None:
        app = self.studio._find_app(slug)
        if app is None:
            _text_response(self, "Unknown app", status=404)
            return
        requested = _query_value(self.path, "version")
        selected_version = self.studio._app_version_option(slug, requested)
        if requested and (not selected_version or selected_version['id'] != requested):
            self.studio._json_response(self, {'error': 'Launch destination changed. Refresh Studio.'}, status=409)
            return
        if selected_version and selected_version.get("mode") == "external":
            target_url = selected_version["endpoint"]
            self.studio._record_item_event(
                slug,
                "open",
                ok=True,
                message=f"opened {selected_version['label']}",
                details={"url": target_url, "version": selected_version["id"]},
            )
            self._open_external(f"{app.name} {selected_version['id'].upper()}", target_url, "app")
            return
        status = self.studio._start_app(app)
        inline = self.headers.get("X-Studio-Inline") == "1"
        if status.get('blocked') or status.get('standalone'):
            if inline:
                self.studio._json_response(self,status)
                return
            _text_response(self,pages._action_result_html(app.name,status['diagnostic']),content_type='text/html')
            return
        if status.get("ready"):
            target_url = str(status.get("runtime_url") or status.get("url") or app.url)
            tab_focus = self.studio._focus_existing_browser_tab(target_url)
            if tab_focus.get("focused"):
                status["focused_existing_tab"] = True
                status["tab_focus"] = tab_focus
                with self.studio._launcher_log(app).open("a", encoding="utf-8") as fh:
                    fh.write(
                        f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] Focused existing browser tab "
                        f"for {target_url} in {tab_focus.get('browser', 'browser')}\n"
                    )
        if inline:
            self.studio._json_response(self,status)
            return
        _text_response(
            self,
            self.studio._app_loading_html(
                app,
                status,
            ),
            content_type="text/html",
        )

    def do_POST(self) -> None:
        if studio_auth.protect(self):
            return
        if studio_auth.action_path(urlparse(self.path).path):
            self.studio._reload_catalog()
            self._dispatch_get()
            return
        if studio_credentials.handle(self, mutation=True):
            return
        path = urlparse(self.path).path
        self.studio._reload_catalog()
        if path.startswith('/api/open-media/'):
            slug=path.removeprefix('/api/open-media/')
            file=self.studio._media_file(slug,'cover.jpg')
            try:
                if not file:raise ValueError('Missing media')
                subprocess.run(['/usr/bin/open',str(file.parent)],check=True,timeout=5)
                self.studio._json_response(self,{'ok':True})
            except (OSError,ValueError,subprocess.SubprocessError):
                self.studio._json_response(self,{'error':'Unable to open media folder'},status=400)
            return
        if path == "/api/deliverables":
            from app import deliverables
            try:
                size=int(self.headers.get('Content-Length','0'))
                if not 0<size<=17_000_000:raise ValueError('Invalid size')
                payload=json.loads(self.rfile.read(size))
                if not isinstance(payload,dict):raise ValueError('Invalid request')
                result=deliverables.handle(payload)
            except (ValueError,TypeError,KeyError,OSError,AttributeError,RecursionError,
                    subprocess.SubprocessError,deliverables.zipfile.BadZipFile,deliverables.ET.ParseError,RuntimeError):
                self.studio._json_response(self,{'error':'Check IDs, dates, work units and nonfinancial text. For scanned or unsupported documents paste the schedule.'},status=400)
            else:self.studio._json_response(self,result)
            return
        if path == "/api/directory":
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 32_768:
                    raise ValueError("Unexpected request size")
                data = json.loads(self.rfile.read(size))
                if not isinstance(data, dict):
                    raise ValueError("Unexpected directory request")
                result = project_directory.handle(data)
                self.studio._json_response(self, result)
            except (OSError, ValueError, TypeError, KeyError, RuntimeError, AttributeError, RecursionError, subprocess.SubprocessError):
                self.studio._json_response(self, {"error": "Check folder access and refresh. If the app moved, check its launch settings."}, status=400)
            return
        if path == "/api/preferences":
            try:
                size=int(self.headers.get('Content-Length','0'))
                if not 0 < size <= 2_000_000: raise ValueError('Preferences exceed limit')
                values=json.loads(self.rfile.read(size))
                with self.studio._ITEM_STATE_LOCK: save_preferences(state_root(), values)
                self.studio._json_response(self, {'ok':True})
            except (ValueError, TypeError) as error:
                self.studio._json_response(self, {'error':str(error)},status=400)
            return
        self._dispatch_project_changes(path)

    def _dispatch_project_changes(self, path: str) -> None:
        if path == "/api/projects/manage":
            try:
                size=int(self.headers.get('Content-Length','0'))
                if not 0<size<=65536:
                    raise ValueError('Invalid request size')
                data=json.loads(self.rfile.read(size))
                if data['action']=='setup':
                    discovery.setup(data['slug'],data['approval'])
                else:
                    revision = discovery.change(data)
                    if data['action'] == 'deployment':
                        self.studio._reload_catalog()
                        self.studio._json_response(self, dict(revision=revision, versions=self.studio._app_version_options(data['slug'])))
                        return
                self.studio._reload_catalog()
                self.studio._json_response(self,{'ok':True})
            except (ValueError,TypeError,KeyError,AttributeError,OSError,RuntimeError,subprocess.SubprocessError) as error:
                self.studio._json_response(self,{'error':str(error)},status=400)
            return
        if path == "/api/projects/categories":
            try:
                from app.registry import assign_categories, save_catalog
                size = int(self.headers.get('Content-Length', '0'))
                if not 0 < size <= 65536:
                    raise ValueError('Expected category assignments smaller than 64 KB')
                assignments = json.loads(self.rfile.read(size))
                with self.studio._ITEM_STATE_LOCK:
                    save_catalog(assign_categories(catalog(), assignments))
                self.studio._reload_catalog()
                self.studio._json_response(self, {'ok': True})
            except (ValueError, TypeError) as error:
                self.studio._json_response(self, {'error': str(error)}, status=400)
            return
        if path.startswith("/api/apps/") and path.endswith(("/launch","/restart")):
            slug = path.split("/")[3]
            app = self.studio._find_app(slug)
            if app is None:
                self.studio._json_response(self, {"error": "Unknown app"}, status=404)
                return
            self.studio._json_response(self, self.studio._start_app(app,restart=path.endswith("/restart")))
            return
        if path.startswith("/api/apps/") and path.endswith("/stop"):
            slug = path.split("/")[3]
            app = self.studio._find_app(slug)
            if app is None:
                self.studio._json_response(self, {"error": "Unknown app"}, status=404)
                return
            self.studio._json_response(self, self.studio._stop_app(app))
            return
        self.studio._json_response(self, {"error": "Not found"}, status=404)
