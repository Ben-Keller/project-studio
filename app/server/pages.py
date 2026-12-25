"""Standalone launch and diagnostic pages. Native actions run in the launcher."""
from __future__ import annotations

import html
import json
from typing import Any

from app import navigation
from app.launchers import AppLauncher


def _focused_tab_html(name: str, url: str, tab_focus: dict[str, Any]) -> str:
    browser = html.escape(str(tab_focus.get("browser") or "browser"))
    escaped_name = html.escape(name)
    escaped_url = html.escape(url)
    return f'''<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Opened {escaped_name}</title>
  <style>
    :root {{ color-scheme: dark; font-family: Avenir Next, Helvetica Neue, Helvetica, Arial, sans-serif; }}
    * {{ box-sizing: border-box; }}
    body {{ min-height: 100vh; margin: 0; display: grid; place-items: center; color: #ecf7ff; background: radial-gradient(circle at 18% 16%, rgba(67,184,242,.22), transparent 28rem), linear-gradient(145deg, #05111c, #0a1a28 58%, #08121b); }}
    main {{ width: min(560px, calc(100vw - 32px)); padding: 28px; border: 1px solid rgba(158,214,237,.18); border-radius: 24px; background: rgba(10,28,43,.78); box-shadow: 0 26px 90px rgba(0,0,0,.36); }}
    p.eyebrow {{ margin: 0 0 10px; color: #9ddcf0; font-size: 12px; letter-spacing: .18em; text-transform: uppercase; }}
    h1 {{ margin: 0; font-size: clamp(30px, 6vw, 48px); line-height: .98; letter-spacing: -.05em; }}
    p {{ color: rgba(236,247,255,.68); line-height: 1.55; }}
    a {{ color: #9ddcf0; font-weight: 850; }}
  </style>
</head>
<body>
  <main>
    <p class="eyebrow">Existing tab focused</p>
    <h1>{escaped_name}</h1>
    <p>Project Studio found an existing {browser} tab for this app and brought it forward.</p>
    <p><a href="{escaped_url}" target="_blank" rel="noopener">Open a new tab instead</a> · <a href="/">Back to Project Studio</a></p>
  </main>
  <script>setTimeout(() => window.location.replace('/'), 1200);</script>
</body>
</html>'''


def _app_loading_html(
    app: AppLauncher,
    status: dict[str, Any],
) -> str:
    if status.get("focused_existing_tab"):
        return _focused_tab_html(app.name, str(status.get("runtime_url") or app.url), status.get("tab_focus", {}))
    payload = json.dumps({
        "appId": app.slug,
        "url": status.get("runtime_url") or status.get("url") or app.url,
        "ready": bool(status.get("ready")) or not app.processes,
        "statusUrl": f"/api/apps/{app.slug}/status",
        "launchUrl": f"/api/apps/{app.slug}/launch",
        "diagnostic": str(status.get("diagnostic") or ""),
        "suggestions": [str(item) for item in (status.get("suggestions") or [])],
    }).replace("<", "\\u003c")
    return """<!doctype html><html><head><meta charset="utf-8">
    <title>Project Studio</title><style>
    body{margin:0;background:#f4f5f7;color:#202b3a;font:16px -apple-system,sans-serif;padding:8vh 8vw}
    main{max-width:620px}h1{font-size:30px}p{line-height:1.6}a{color:#1456a0}
    button{padding:10px 20px;border:0;border-radius:8px;background:#203d63;color:white;cursor:pointer}
    </style></head><body><main><a href="/">Back to Project Studio</a>
    <h1 id="heading">Opening app</h1><p id="message">Waiting for the app to be ready...</p>
    <button id="retry" hidden>Retry</button></main><script>
    const app = """ + payload + """;
    const message = document.getElementById('message');
    const retry = document.getElementById('retry');
    let running = false;
    function blocked() {
      return !app.ready && app.diagnostic
        ? app.diagnostic + (app.suggestions && app.suggestions.length ? ' \u2014 ' + app.suggestions.join(' ') : '')
        : '';
    }
    function absorb(state) {
      app.ready = state.ready;
      app.url = state.runtime_url || state.url || app.url;
      app.diagnostic = state.diagnostic || '';
      app.suggestions = state.suggestions || [];
    }
    async function open() {
      if (running) return;
      running = true;
      retry.hidden = true;
      try {
        // A launch that already failed reports a diagnostic. Surface it now rather
        // than polling a server that was never started.
        if (blocked()) throw new Error(blocked());
        const deadline = Date.now() + 90000;
        let delay = 1000;
        while (true) {
          if (!app.ready) {
            const response = await fetch(app.statusUrl);
            if (response.ok) {
              absorb(await response.json());
              if (blocked()) throw new Error(blocked());
            }
          }
          if (app.ready) break;
          if (Date.now() > deadline) throw new Error('App did not start. Check the launch logs, then retry.');
          await new Promise(resolve => setTimeout(resolve, delay));
          delay = Math.min(delay * 2, 5000);
        }
        location.replace(app.url);
      } catch(error) {
        message.textContent = error.message;
        retry.hidden = false;
      } finally { running = false; }
    }
    retry.onclick = async () => {
      retry.hidden = true;
      message.textContent = 'Retrying launch...';
      try {
        const response = await fetch(app.launchUrl, {method: 'POST'});
        if (response.ok) absorb(await response.json());
      } catch {}
      open();
    };
    open();
    </script></body></html>"""


def _logs_html(app: AppLauncher, logs: str) -> str:
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{html.escape(app.name)} logs</title>
  <style>
    :root {{ color-scheme: dark; font-family: Avenir Next, Helvetica Neue, Helvetica, Arial, sans-serif; }}
    body {{ margin: 0; color: #ecf7ff; background: #07111c; }}
    header {{ position: sticky; top: 0; padding: 18px 22px; background: rgba(7,17,28,.9); border-bottom: 1px solid rgba(158,214,237,.18); backdrop-filter: blur(14px); }}
    h1 {{ margin: 0; font-size: 26px; letter-spacing: -.04em; }}
    a {{ color: #9ddcf0; }}
    pre {{ margin: 0; padding: 22px; white-space: pre-wrap; line-height: 1.45; color: #cceeff; font-family: SFMono-Regular, Menlo, Consolas, monospace; }}
  </style>
</head>
<body>
  <header><h1>{html.escape(app.name)} logs</h1><a href="/">Back to launcher</a></header>
  <pre>{html.escape(logs)}</pre>
</body>
</html>"""


def _folder_html(app: AppLauncher, message: str) -> str:
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Open folder</title>
  <style>
    :root {{ color-scheme: dark; font-family: Avenir Next, Helvetica Neue, Helvetica, Arial, sans-serif; }}
    body {{ min-height: 100vh; margin: 0; display: grid; place-items: center; color: #ecf7ff; background: #07111c; }}
    main {{ width: min(560px, calc(100vw - 32px)); padding: 28px; border: 1px solid rgba(158,214,237,.18); border-radius: 24px; background: rgba(10,28,43,.78); }}
    a {{ color: #9ddcf0; }}
  </style>
</head>
<body><main><h1>{html.escape(app.name)}</h1><p>{html.escape(message)}</p><p><a href="/">Back to launcher</a></p></main></body>
</html>"""


def _action_result_html(title: str, message: str, rows: list[str] | None = None) -> str:
    rows_html = "".join(f"<li>{html.escape(row)}</li>" for row in (rows or []))
    details = f"<ul>{rows_html}</ul>" if rows_html else ""
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{html.escape(title)}</title>
  <style>
    :root {{ color-scheme: dark; font-family: Avenir Next, Helvetica Neue, Helvetica, Arial, sans-serif; }}
    body {{ min-height: 100vh; margin: 0; display: grid; place-items: center; color: #ecf7ff; background: radial-gradient(circle at 18% 12%, rgba(255, 122, 122, .18), transparent 30rem), linear-gradient(145deg, #05111c, #0a1a28 55%, #08121b); }}
    main {{ width: min(620px, calc(100vw - 32px)); padding: 28px; border: 1px solid rgba(158,214,237,.18); border-radius: 24px; background: rgba(10,28,43,.82); box-shadow: 0 24px 80px rgba(0,0,0,.34); }}
    h1 {{ margin: 0 0 12px; font-size: clamp(32px, 5vw, 52px); line-height: .98; letter-spacing: -.055em; }}
    p, li {{ color: rgba(236,247,255,.72); line-height: 1.5; }}
    ul {{ margin: 18px 0; padding-left: 20px; }}
    a {{ color: #9ddcf0; font-weight: 800; }}
  </style>
</head>
<body><main><h1>{html.escape(title)}</h1><p>{html.escape(message)}</p>{details}<p><a href="/">Back to launcher</a></p></main></body>
</html>"""


def template_html(template: str, path: str) -> str:
    header = navigation.header(navigation.current_view(path))
    return template.replace("<!-- studio-header -->", header, 1)


def redirect_html(url: str, label: str) -> str:
    return (
        '<!doctype html><html><head><meta http-equiv="refresh" content="0;url='
        + html.escape(url, quote=True)
        + '"></head><body>Opening ' + html.escape(label) + '</body></html>'
    )
