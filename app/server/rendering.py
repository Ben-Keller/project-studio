"""Render the launcher from live catalog and asset services supplied by the caller."""
from __future__ import annotations

import html
import json
from pathlib import Path
import re
import time
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

from app import navigation, projects as discovery
from app.paths import state_root
from app.launchers import AppLauncher

if TYPE_CHECKING:
    from local_tools_launcher import PlaceholderTool, StaticLink


# Preserve CSS precedence and the initialization order of classic scripts.
STYLESHEETS = (
    "portfolio.css",
    "portfolio/preview.css",
    "portfolio/panels.css",
    "studio.css",
    "studio/cards.css",
    "studio/details.css",
    "studio/dialogs.css",
    "studio/layout.css",
)
SCRIPTS = (
    "projects.js",
    "studio/preferences.js",
    "studio/state.js",
    "studio/launch.js",
    "studio/controls.js",
    "studio/targets.js",
    "studio/cards.js",
    "studio/drag.js",
    "studio/details.js",
    "studio/resources.js",
    "studio.js",
    "studio/dialogs.js",
    "portfolio/panels.js",
    "portfolio.js",
    "profiles.js",
)


def _stylesheet_links(studio):
    return "\n".join(
        f'  <link rel="stylesheet" href="{html.escape(studio._asset_url_versioned(name))}" />'
        for name in STYLESHEETS
    )


def _script_tags(studio):
    return "\n".join(
        f'  <script src="{html.escape(studio._asset_url_versioned(name))}"></script>'
        for name in SCRIPTS
    )


def _index_preload_links(studio, apps, links, placeholders) -> str:
    assets: list[str] = []

    def add(relative_path: str | None) -> None:
        if relative_path and studio._asset_exists(relative_path) and relative_path not in assets:
            assets.append(relative_path)

    slugs = [app.slug for app in apps]
    slugs.extend(link.slug for link in links)
    slugs.extend(tool.slug for tool in placeholders)
    # Only prioritize the first visible icons; off-screen previews must not
    # compete with the styles and scripts needed to display the launcher.
    for slug in slugs[:6]:
        add(studio._card_asset(slug, "icon"))

    return "\n".join(
        f'  <link rel="preload" as="image" href="{html.escape(studio._asset_url(asset))}" />'
        for asset in assets
    )


def _detail_attrs(
    studio,
    *,
    slug: str,
    name: str,
    note: str,
    kind: str,
    endpoint: str,
    launch_url: str,
    logs_url: str = "",
    folder_url: str = "",
    stop_api: str = "",
    disabled: bool = False,
    static: bool = False,
) -> str:
    group = studio._card_group(slug)
    copy = studio.PORTFOLIO_COPY.get(slug, {})
    photos = [studio._asset_url(path) for path in studio._card_photo_assets(slug)]
    icon_url = studio._asset_url(studio._card_asset(slug, "icon"))
    description = copy.get("description") or (
        "This project is organized as a working interface inside Project Studio, with local launch controls, "
        "documentation, status monitoring, and portfolio presentation metadata available from one place."
    )
    detail_tags = list(copy.get("tags") or [group["label"], kind, "Project Studio"])
    seen_tags = {str(item).casefold() for item in detail_tags}
    for tag_label in studio._card_tag_labels(slug):
        if tag_label.casefold() not in seen_tags:
            detail_tags.append(tag_label)
            seen_tags.add(tag_label.casefold())
    attrs = {
        "data-curated": "unknown",
        "data-filter-tags": json.dumps(_filter_tags(studio, slug)),
        "data-added": str(int(studio._user_catalog.get("added",{}).get(slug,0))),
        "data-detail-name": name,
        "data-detail-note": note,
        "data-detail-description": description,
        "data-detail-headline": copy.get("headline") or note,
        "data-detail-role": copy.get("role") or "Project design, implementation, and local workflow packaging",
        "data-detail-tags": json.dumps(detail_tags),
        "data-detail-tech": json.dumps(copy.get("techStack") or ["Local app", "Project Studio"]),
        "data-detail-photos": json.dumps(photos),
        "data-detail-icon-url": icon_url,
        "data-detail-kind": kind,
        "data-detail-group": group["label"],
        "data-detail-endpoint": endpoint,
        "data-detail-launch-url": launch_url,
        "data-detail-logs-url": logs_url,
        "data-detail-folder-url": folder_url,
        "data-detail-stop-api": stop_api,
        "data-detail-doc-url": studio._card_reference_url(slug, "doc"),
        "data-detail-pdf-url": studio._card_reference_url(slug, "pdf"),
        "data-detail-static": str(static).lower(),
        "data-detail-disabled": str(disabled).lower(),
        "data-detail-versions": json.dumps(studio._app_version_options(slug)),
        "data-detail-default-version": studio._metadata("APP_DEFAULT_VERSIONS").get(slug, ""),
    }
    return " ".join(f'{key}="{html.escape(value)}"' for key, value in attrs.items())


def _default_app_note(app: AppLauncher) -> str:
    return app.note or "Local development tool launched from its live project folder."


def _card_photos_html(studio, slug: str, label: str) -> str:
    photos = [studio._asset_url(photo) for photo in studio._card_photo_assets(slug)]
    if len(photos) < 2:
        return ''
    shots = ''.join(f'<span class="tool-card__shot" style="background-image:url(\'{html.escape(src)}\')"></span>'
                    for src in photos[:3])
    return f'<div class="tool-card__photos" aria-label="{html.escape(label)} preview images">{shots}</div>'


def _card_address(endpoint: str) -> str:
    """Show only a useful address, without query parameters or desktop placeholders."""
    try:
        url = urlparse(endpoint)
        host, port = url.hostname, url.port
    except ValueError:
        return ""
    if url.scheme not in ("http", "https") or not host or port == 1:
        return ""
    if host in ("127.0.0.1", "localhost", "::1"):
        return f"localhost:{port}" if port else "localhost"
    return host


def _card_body_html(
    studio,
    *,
    slug: str,
    name: str,
    note: str,
    group_label: str,
    endpoint: str,
    planned: bool = False,
) -> str:
    first = slug in studio._user_catalog.get('discovered', {})
    status = "New project" if first else "Planned" if planned else "Checking"
    badge = f'<span class="category-status"> · {status}</span>' if planned else ''
    address = _card_address(endpoint)
    address_html = (f'<div class="tool-card__meta-endpoint"><dt>Address</dt><dd>{html.escape(address)}</dd></div>'
                    if address else '')
    headline = studio.PORTFOLIO_COPY.get(slug, {}).get("headline")
    summary = headline if headline and headline != name else note or ""
    return f"""
            <div class="tool-card__body">
              <div class="tool-card__heading">
                <span class="category-chip">{html.escape(group_label)}{badge}</span>
                <h2>{html.escape(name)}</h2>
                {f'<span class="planned-chip">{status}</span>' if planned else ""}
              </div>
              <div class="completion-meter" data-completion-meter data-score="0" aria-label="{html.escape(name)} completion">
                <button type="button" data-completion-value="1" title="Set completion to 1 of 5"></button>
                <button type="button" data-completion-value="2" title="Set completion to 2 of 5"></button>
                <button type="button" data-completion-value="3" title="Set completion to 3 of 5"></button>
                <button type="button" data-completion-value="4" title="Set completion to 4 of 5"></button>
                <button type="button" data-completion-value="5" title="Set completion to 5 of 5"></button>
              </div>
              <p class="tool-card__note">{html.escape(summary)}</p>
              <dl class="tool-card__meta">
                <div><dt>Status</dt><dd data-role="status-label">{status}</dd></div>
                <div><dt>Last opened</dt><dd data-role="opened-label">Never</dd></div>
                {address_html}
              </dl>
              {_card_photos_html(studio, slug, name)}
            </div>
    """


def _repo_times(paths: list[Path]) -> tuple[int, int]:
    created_values: list[float] = []
    modified_values: list[float] = []
    for path in paths:
        try:
            stat = path.stat()
        except OSError:
            continue
        created_values.append(getattr(stat, "st_birthtime", stat.st_ctime))
        modified_values.append(stat.st_mtime)
    now = int(time.time())
    created = int(min(created_values)) if created_values else now
    modified = int(max(modified_values)) if modified_values else now
    return created, modified


def _app_card_attrs(studio, app: AppLauncher, order: int) -> str:
    group = studio._card_group(app.slug)
    created, modified = _repo_times([process.repo for process in app.processes])
    return (
        f'data-slug="{html.escape(app.slug)}" '
        f'data-category="{html.escape(group["category"])}" '
        f'data-agency="{html.escape(group["agency"])}" '
        f'data-group-label="{html.escape(group["label"])}" '
        f'data-tags="{html.escape(" ".join(studio._card_tags(app.slug)))}" '
        f'data-created="{created}" '
        f'data-modified="{modified}" '
        f'data-name="{html.escape(app.name.lower())}" '
        f'data-order="{order}"'
    )


def _static_card_attrs(studio, link: StaticLink, order: int) -> str:
    group = studio._card_group(link.slug)
    created, modified = _repo_times([studio.PROJECT_STUDIO_ASSETS / studio._card_asset(link.slug, "photo")])
    return (
        f'data-slug="{html.escape(link.slug)}" '
        f'data-category="{html.escape(group["category"])}" '
        f'data-agency="{html.escape(group["agency"])}" '
        f'data-group-label="{html.escape(group["label"])}" '
        f'data-tags="{html.escape(" ".join(studio._card_tags(link.slug)))}" '
        f'data-created="{created}" '
        f'data-modified="{modified}" '
        f'data-name="{html.escape(link.name.lower())}" '
        f'data-order="{order}"'
    )


def _placeholder_card_attrs(studio, tool: PlaceholderTool, order: int) -> str:
    group = studio._card_group(tool.slug)
    created, modified = _repo_times([studio.PROJECT_STUDIO_ASSETS / studio._card_asset(tool.slug, "photo")])
    first = tool.slug in studio._user_catalog.get('discovered',{})
    return (
        f'data-discovered="{str(first).lower()}" '
        f'data-slug="{html.escape(tool.slug)}" '
        f'data-category="{html.escape(group["category"])}" '
        f'data-agency="{html.escape(group["agency"])}" '
        f'data-group-label="{html.escape(group["label"])}" '
        f'data-tags="{html.escape(" ".join(studio._card_tags(tool.slug)))}" '
        f'data-created="{created}" '
        f'data-modified="{modified}" '
        f'data-name="{html.escape(tool.name.lower())}" '
        f'data-disabled="{str(not first).lower()}" '
        f'data-order="{order}"'
    )


def _app_mark_html(
    studio,
    *,
    slug: str,
    motif: str,
    primary: str,
    secondary: str,
    accent: str,
    glyph: str,
) -> str:
    photo = studio._asset_url(studio._card_asset(slug, "photo"))
    icon = studio._asset_url(studio._card_asset(slug, "icon"))
    photo_style = f"--card-photo:url('{html.escape(photo)}');" if photo else ""
    brand = (
        f'<img class="app-mark__brand" src="{html.escape(icon)}" alt="" loading="eager" decoding="sync" fetchpriority="high" />'
        if icon
        else ""
    )
    return f"""
            <div
              class="app-mark app-mark--{html.escape(motif)}"
              data-brand="{str(bool(icon)).lower()}"
              style="--icon-primary:{html.escape(primary)};--icon-secondary:{html.escape(secondary)};--icon-accent:{html.escape(accent)};{photo_style}"
              aria-hidden="true"
            >
              <span class="app-mark__photo"></span>
              {brand}
              <span class="app-mark__glyph">{html.escape(glyph)}</span>
            </div>
    """


# Group only the filters. Primary and secondary tags in the catalog remain intact.
_INDEPENDENT_TAGS = ('independent', 'matchgrant', 'research')
_TAG_GROUPS = {
    'UN': ('UNDP', 'UNFCCC', 'GEF'),
    'Clients': ('Chaski', 'NP4SE'),
    'Documentary': (),
    'Personal': (),
    'Other': _INDEPENDENT_TAGS,
}
_TAG_FOLDERS = {tag.casefold(): group for group, tags in _TAG_GROUPS.items()
                for tag in (group, *tags)}


def _filter_tags(studio, slug):
    labels = [studio._card_group(slug)['label'], *studio._card_tag_labels(slug)]
    aliases = {'sgp': 'UNDP SGP', 'seh': 'UNDP SEH', 'more': 'Other'}
    return sorted({aliases.get(label.casefold(), label) for label in labels}, key=str.casefold)


def _tag_folder(label):
    key = label.casefold()
    return 'UN' if key.startswith('undp ') else _TAG_FOLDERS.get(key, 'Other')


def _tag_choices(folder, members):
    # Keep the previous Independent selection available as one choice in Other.
    if folder == 'Other':
        independent = [tag for tag in members if tag.casefold() in _INDEPENDENT_TAGS]
        if any(tag.casefold() == 'independent' for tag in independent):
            yield 'Independent', independent
        for label in members:
            if label.casefold() not in ('independent', 'other'):
                yield label, [label]
        general = [tag for tag in members if tag.casefold() == 'other']
        if general:
            yield 'General', general
        return

    # Retain the all-UNDP filter alongside individual programmes in a mixed UN group.
    programmes = [tag for tag in members if tag.casefold().startswith('undp ')]
    undp = [tag for tag in members if tag.casefold() == 'undp' or tag in programmes]
    if 1 < len(undp) < len(members):
        yield 'UNDP', undp
    for label in members:
        title = label
        if label in programmes:
            title = label[5:].strip()
        elif label.casefold() == 'undp' and programmes:
            title = 'UNDP General'
        elif label.casefold() == folder.casefold():
            title = 'General'
        yield title, [label]


def _tag_sliders(studio, projects):
    labels = {label for item in projects for label in _filter_tags(studio, item['slug'])}

    def button(title, members, *, selected=False, controls=None):
        value = html.escape(json.dumps(members))
        attrs = 'class="active" aria-pressed="true"' if selected else 'aria-pressed="false"'
        if controls:
            attrs += f' aria-controls="{controls}" aria-expanded="false"'
        return f'<button type="button" data-filter="{value}" {attrs}>{html.escape(title)}</button>'

    groups = [button('All', [], selected=True)]
    children = []
    for i, folder in enumerate(_TAG_GROUPS):
        members = sorted((label for label in labels if _tag_folder(label) == folder), key=str.casefold)
        if not members:
            continue
        title = 'UN & GEF' if folder == 'UN' and any(tag.casefold() == 'gef' for tag in members) else folder
        if len(members) == 1 and members[0].casefold() in (folder.casefold(), 'uncategorized'):
            groups.append(button(title, members))
            continue
        row = f'tagGroup{i}'
        groups.append(button(title, members, controls=row))
        choices = button('All', members, selected=True)
        choices += ''.join(button(name, tags) for name, tags in _tag_choices(folder, members))
        children.append(f'<div id="{row}" class="segmented segmented--tags" role="group" '
                        f'aria-label="{html.escape(title)} tags" hidden>{choices}</div>')
    return ('<div id="tagGroups" class="segmented" role="group" aria-label="Tags">'
            + ''.join(groups) + '</div>' + ''.join(children))


# Integer positions preserve the original seven saved widths. The slider
# interpolates between them, and Auto uses the same scale.
CARD_WIDTHS = (180, 230, 280, 350, 430, 535, 650)


def _card_zoom(saved):
    if saved == "classic":
        return "0"
    if isinstance(saved, str) and re.fullmatch(r"(?:[0-5](?:\.[0-9]{1,2})?|6(?:\.0{1,2})?)", saved):
        return format(float(saved), 'g')
    return "auto"


def _index_html(studio, url, apps, links, placeholders) -> str:
    prefs = studio.preferences(state_root())
    default = "Portfolio" if prefs.get("projectStudioMode") == "portfolio" else "Studio"
    active = navigation.current_view(url, default)
    zoom = _card_zoom(prefs.get('studioCardLayout'))
    position = '2' if zoom == 'auto' else zoom
    step = float(position)
    lower = int(step)
    width = CARD_WIDTHS[lower] + (step - lower) * (CARD_WIDTHS[min(lower+1, 6)] - CARD_WIDTHS[lower])
    layout = 'classic' if zoom == '0' else 'visual'
    tools = """
    <div class="header-status" aria-label="Studio status">
      <section class="resource-advisor" id="resourceAdvisor" aria-label="Resource monitor">
        <button class="resource-advisor__toggle" id="resourceAdvisorToggle" type="button" aria-expanded="false" title="Show running app resources">
          <strong id="resourceAdvisorSummary">Resources</strong>
        </button>
        <div class="resource-advisor__panel" id="resourceAdvisorPanel" hidden>
          <table class="resource-table" aria-label="Running app resource usage">
            <thead>
              <tr>
                <th><button type="button" data-resource-sort="name" aria-pressed="false">App</button></th>
                <th><button class="active" type="button" data-resource-sort="cpu" aria-pressed="true">CPU</button></th>
                <th><button type="button" data-resource-sort="memory" aria-pressed="false">RAM</button></th>
                <th><button type="button" data-resource-sort="runtime" aria-pressed="false">Run</button></th>
                <th><span>Stop</span></th>
              </tr>
            </thead>
            <tbody id="resourceAdvisorList"><tr><td colspan="5"><p class="resource-advisor__empty">Loading resource usage...</p></td></tr></tbody>
          </table>
          <p class="resource-advisor__note">Measured from Project Studio-managed server processes and child processes.</p>
        </div>
      </section>
    </div>
"""
    projects = [item for kind in ('apps', 'links', 'planned') for item in studio._user_catalog[kind]]
    groups = {studio._card_group(item['slug'])['category']: studio._card_group(item['slug'])['label'] for item in projects}
    category_options = ''.join(f'<option value="{html.escape(label)}"></option>' for label in sorted(set(groups.values())) if label != 'Uncategorized')
    category_fields = ''.join(
        f'<label>{html.escape(item["name"])}<input data-category-project="{html.escape(item["slug"])}" list="categoryOptions" maxlength="60" value="{html.escape(item.get("category", studio._metadata("CARD_GROUPS").get(item["slug"], {}).get("label", "")))}" placeholder="Uncategorized"></label>'
        for item in projects)
    initial_payload = json.dumps(
        {"apps": [studio._default_status(app) for app in apps] + [studio._static_link_status(link) for link in links]}
    ).replace("</", "<\\/")
    portfolio_payload = json.dumps(studio._portfolio_payload(apps, links, placeholders)).replace("</", "<\\/")
    app_cards = "".join(
        f"""
        <article class="tool-card" draggable="false" {_app_card_attrs(studio, app, index)} {_detail_attrs(studio, slug=app.slug, name=app.name, note=_default_app_note(app), kind="Local app", endpoint=app.url, launch_url=f"/apps/{app.slug}/open", logs_url=f"/apps/{app.slug}/logs", folder_url=f"/apps/{app.slug}/folder", stop_api=f"/api/apps/{app.slug}/stop")}>
          <div class="tool-card__main" draggable="false" role="button" tabindex="0" data-open-detail aria-label="View {html.escape(app.name)}">
            {_app_mark_html(studio, slug=app.slug, motif=app.icon.motif, primary=app.icon.primary, secondary=app.icon.secondary, accent=app.icon.accent, glyph=app.icon.glyph)}
            {_card_body_html(studio, slug=app.slug, name=app.name, note=app.note, group_label=studio._card_group(app.slug)["label"], endpoint=app.url)}
          </div>
          <span class="status-dot" data-role="dot" title="Checking"></span>
          <span class="tool-card__recent" data-role="recent-label" hidden></span>
          <button class="pin-button" type="button" data-pin aria-label="Pin {html.escape(app.name)}">☆</button>
          <details class="card-menu">
            <summary aria-label="{html.escape(app.name)} menu">...</summary>
            <div class="card-menu__panel">
              <button type="button" data-open-detail-menu>View details</button>
              <button type="button" data-open-media>Open media folder</button>
              <button type="button" data-manage-app>Manage app</button>
              <a href="/apps/{html.escape(app.slug)}/open" data-launch-control data-launch-kind="menu">Launch app</a>
              <button type="button" data-deployment>Add launch links</button>
              <a href="/apps/{html.escape(app.slug)}/logs" target="_blank" rel="noopener">Open logs</a>
              <a href="/apps/{html.escape(app.slug)}/folder" target="_blank" rel="noopener">Open repo folder</a>
              <button type="button" data-link-project>Link to project</button>
              <button type="button" data-work-action="deliverables">Open Deliverables</button>
              <button type="button" data-work-action="register">Open Work Register</button>
              <button type="button" data-activity-toggle>Move to inactive</button>
              <button type="button" data-control="restart">Restart app</button>
              <button type="button" class="danger" data-control="stop">Stop app</button>
            </div>
          </details>
        </article>
        """
        for index, app in enumerate(apps)
    )
    local_count = len(apps)
    static_cards = "".join(
        f"""
        <article class="tool-card tool-card--static" draggable="false" {_static_card_attrs(studio, link, local_count + index)} {_detail_attrs(studio, slug=link.slug, name=link.name, note=link.note, kind="External link", endpoint=link.url, launch_url=f"/links/{link.slug}/open", static=True)}>
          <div class="tool-card__main" draggable="false" role="button" tabindex="0" data-open-detail aria-label="View {html.escape(link.name)}">
            {_app_mark_html(studio, slug=link.slug, motif=link.icon_motif, primary=link.icon_primary, secondary=link.icon_secondary, accent=link.icon_accent, glyph=link.icon_glyph)}
            {_card_body_html(studio, slug=link.slug, name=link.name, note=link.note, group_label=studio._card_group(link.slug)["label"], endpoint=link.url)}
          </div>
          <span class="status-dot external status-dot--external" data-role="dot" title="External link"></span>
          <span class="tool-card__recent" data-role="recent-label" hidden></span>
          <button class="pin-button" type="button" data-pin aria-label="Pin {html.escape(link.name)}">☆</button>
          <details class="card-menu">
            <summary aria-label="{html.escape(link.name)} menu">...</summary>
            <div class="card-menu__panel">
              <button type="button" data-open-detail-menu>View details</button>
              <button type="button" data-open-media>Open media folder</button>
              <button type="button" data-manage-app>Manage app</button>
              <a href="/links/{html.escape(link.slug)}/open" data-launch-control data-launch-kind="menu">Open website</a>
              <button type="button" data-activity-toggle>Move to inactive</button>
            </div>
          </details>
        </article>
        """
        for index, link in enumerate(links)
    )
    placeholder_start = local_count + len(links)
    def first_run(tool):
        return tool.slug in studio._user_catalog.get('discovered',{})
    placeholder_cards = "".join(
        f"""
        <article class="tool-card {"" if first_run(tool) else "tool-card--placeholder"}" draggable="false" {_placeholder_card_attrs(studio, tool, placeholder_start + index)} {_detail_attrs(studio, slug=tool.slug, name=tool.name, note=tool.note, kind="New project" if first_run(tool) else "Planned", endpoint="First launch" if first_run(tool) else "Not configured", launch_url="#first-run" if first_run(tool) else "", disabled=not first_run(tool))}>
          <div class="tool-card__main {"" if first_run(tool) else "tool-card__main--disabled"}" draggable="false" role="button" tabindex="0" data-open-detail aria-label="View {html.escape(tool.name)} placeholder">
            {_app_mark_html(studio, slug=tool.slug, motif=tool.icon_motif, primary=tool.icon_primary, secondary=tool.icon_secondary, accent=tool.icon_accent, glyph=tool.icon_glyph)}
            {_card_body_html(studio, slug=tool.slug, name=tool.name, note=tool.note, group_label=studio._card_group(tool.slug)["label"], endpoint="Not configured", planned=True)}
          </div>
          <span class="status-dot status-dot--planned" title="{"New project" if first_run(tool) else "Planned"}"></span>
          <span class="tool-card__recent" data-role="recent-label" hidden></span>
          <button class="pin-button" type="button" data-pin aria-label="Pin {html.escape(tool.name)}">☆</button>
          <details class="card-menu">
            <summary aria-label="{html.escape(tool.name)} menu">...</summary>
            <div class="card-menu__panel">
              <button type="button" data-open-detail-menu>View details</button>
              <button type="button" data-open-media>Open media folder</button>
              <button type="button" data-manage-app>Manage app</button>
              <button type="button" data-activity-toggle>Move to active</button>
            </div>
          </details>
        </article>
        """
        for index, tool in enumerate(placeholders)
    )
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Project Studio</title>
  <meta name="color-scheme" content="dark" />
  <style>html,body {{ background: #07111c; color: #ecf7ff; }}</style>
{_stylesheet_links(studio)}
{_index_preload_links(studio, apps, links, placeholders)}
</head>
<body>
  {navigation.header(active, tools)}
  <main>
    <section class="mode-view mode-view--active" id="studioMode" data-revision="{discovery.digest(studio._user_catalog)}" data-mode-view="studio"{' hidden' if active == 'Portfolio' else ''}>
      <section class="control-panel" aria-label="Project Studio filters">
        {_tag_sliders(studio, projects)}
        <button type="button" id="editCategoriesButton">Edit tags</button>
        <div class="app-display" role="group" aria-label="Card size">
          <button type="button" id="zoomOut" aria-label="Zoom out" title="Smaller cards">−</button>
          <input type="range" id="cardZoom" aria-label="Card size" min="0" max="6" step="0.01" value="{position}"
                 data-widths="{json.dumps(CARD_WIDTHS)}" style="--fill:{step/6:.4%}">
          <button type="button" id="zoomIn" aria-label="Zoom in" title="Larger cards">+</button>
          <button type="button" id="zoomAuto" aria-pressed="{str(zoom == 'auto').lower()}" title="Fit cards automatically">Auto</button>
        </div>
        <div class="control-tools">
          <label class="studio-search" for="studioSearch">
            <span>Search</span>
            <input id="studioSearch" type="search" autocomplete="off" placeholder="Search" />
          </label>
          <div class="sort-controls visible" id="sortControls">
            <div class="sort-buttons" role="group" aria-label="Sort apps">
              <button class="sort-button active" type="button" data-sort="modified" aria-label="Sort by last opened" title="Sort by last opened" aria-pressed="true">Recent</button>
              <button class="sort-button" type="button" data-sort="name" aria-label="Sort A to Z" aria-pressed="false">A→Z</button>
              <button class="sort-button" type="button" data-sort="created" aria-label="Sort by created date" aria-pressed="false">Newest</button>
              <button class="sort-button sort-button--manual" type="button" data-sort="manual" title="Use manual order" aria-label="Use manual order" aria-pressed="false">Manual</button>
            </div>
          </div>
        </div>
      </section>
      <section class="grid" id="grid" data-layout-mode="{layout}" data-zoom="{zoom}" style="--tile:{width:g}px" data-media="{studio._media_stamp()}">
          <div class="section-divider" id="activeDivider" data-activity-drop="active">
            <span>Active</span>
            <div class="section-divider__actions">
              <a class="section-divider__button section-divider__button--danger" href="/stop-all" title="Stop all local apps" aria-label="Stop all local apps">⏹ All</a>
              <button class="section-divider__button" type="button" id="refresh" title="Reset status" aria-label="Reset status">Reset</button>
            </div>
          </div>
          {app_cards}{static_cards}{placeholder_cards}
          <div class="section-divider section-divider--inactive" id="inactiveDivider" data-activity-drop="inactive" aria-label="Inactive projects"></div>
      </section>
    </section>
    <section class="mode-view portfolio-mode" id="portfolioMode" data-mode-view="portfolio" hidden>
      <script type="application/json" id="portfolioData">{portfolio_payload}</script>
      <section class="portfolio-stage" aria-label="Portfolio preview">
        <div class="portfolio-stage__bar">
          <div>
            <p class="portfolio-eyebrow">Portfolio Mode</p>
            <h2 id="portfolioStageTitle">Project Studio Portfolio</h2>
          </div>
          <div class="portfolio-stage__meta"><span id="portfolioStageMeta"></span>
            <button type="button" id="profileExports">Review &amp; export</button>
          </div>
          <details class="portfolio-settings" aria-label="Portfolio settings">
            <summary>Customize</summary>
            <div class="portfolio-settings__head">
              <div>
                <p class="portfolio-eyebrow">Presentation controls</p>
                <h2>Customize portfolio</h2>
              </div>
              <button class="portfolio-reset" type="button" id="portfolioReset">Reset</button>
            </div>
            <div class="portfolio-settings__content" id="portfolioSettings"></div>
          </details>
        </div>
        <div class="portfolio-template-rail" id="portfolioTemplateRail" aria-label="Portfolio templates" hidden></div>
        <div class="portfolio-preview" id="portfolioPreview" aria-live="polite"></div>
      </section>
    </section>
  </main>
  <section class="detail-modal" id="detailModal" hidden role="dialog" aria-modal="true" aria-labelledby="detailTitle" tabindex="-1">
    <div class="detail-modal__backdrop" data-close-detail></div>
    <article class="detail-modal__panel">
      <div class="detail-modal__visual" id="detailVisual">
        <div class="detail-logo" id="detailLogo"></div>
        <div class="detail-photo-grid" id="detailPhotos"></div>
        <div class="detail-photo-viewer" id="detailPhotoViewer" hidden>
          <button class="detail-photo-viewer__close" type="button" id="detailPhotoViewerClose" aria-label="Close preview">×</button>
          <img id="detailPhotoViewerImage" alt="" />
          <span id="detailPhotoViewerLabel">Preview</span>
        </div>
      </div>
      <div class="detail-modal__content">
        <div class="detail-modal__top">
          <div class="detail-modal__eyebrow"><span id="detailKind">Tool</span><span id="detailStatus">Status</span></div>
          <div class="detail-modal__title-row">
            <div class="detail-title-stack">
              <div class="detail-title-inline">
                <h2 id="detailTitle"><span id="detailTitleText">Project Studio app</span></h2>
                <button class="detail-name-edit" type="button" id="detailRenameToggle" aria-label="Edit app name">✎</button>
              </div>
              <div class="detail-title-edit" id="detailRenameRow" hidden>
                <input id="detailRename" type="text" aria-label="Display name" />
                <button class="detail-action" id="detailRenameSave" type="button">Save</button>
                <button class="detail-action" id="detailRenameCancel" type="button">Cancel</button>
              </div>
            </div>
            <button class="detail-close" type="button" data-close-detail aria-label="Close app details">×</button>
          </div>
          <p class="detail-modal__note" id="detailNote"></p>
          <p class="detail-modal__description" id="detailDescription"></p>
          <div class="detail-diagnostic" id="detailDiagnostic" hidden></div>
        </div>
        <div class="detail-modal__body">
          <section class="detail-action-zone detail-action-zone--primary" aria-label="Primary action">
            <a class="detail-launch" id="detailLaunch" href="#">↗ Launch App</a>
            <button class="deployment-edit" type="button" id="detailDeployment" hidden>Add launch links</button>
          </section>
          <section class="detail-meta-board" aria-label="Project metadata">
            <div><dt>Group</dt><dd id="detailGroup">-</dd></div>
            <div><dt>Endpoint</dt><dd id="detailEndpoint">-</dd></div>
            <div><dt>Completion</dt><dd id="detailCompletion">0 of 5</dd></div>
            <div><dt>Updated</dt><dd id="detailUpdated">-</dd></div>
            <div><dt>Role</dt><dd id="detailRole">-</dd></div>
          </section>
          <section class="detail-chip-cloud" id="detailChipCloud" aria-label="Tags and technology"></section>
          <section class="detail-action-zone" aria-label="Links and documentation">
            <div class="detail-zone-head"><span>Links</span><small>Documentation, folders, logs, and project files</small></div>
            <div class="detail-link-grid">
              <button class="detail-action" id="detailPreview" type="button" hidden>Load preview</button>
              <button class="detail-action" id="detailDocs" type="button">Readme</button>
              <a class="detail-action" id="detailDocDownload" href="#" download>Download readme</a>
              <a class="detail-action" id="detailPdf" href="#" target="_blank" rel="noopener">PDF documentation</a>
              <a class="detail-action" id="detailFolder" href="#" target="_blank" rel="noopener">Folder / repo</a>
              <a class="detail-action" id="detailLogs" href="#" target="_blank" rel="noopener">Logs</a>
            </div>
          </section>
          <section class="detail-action-zone detail-action-zone--manage" aria-label="Management actions">
            <div class="detail-zone-head"><span>Manage</span><small>Layout, status, and local process controls</small></div>
            <div class="detail-manage-grid">
              <button class="detail-action" id="detailStar" type="button">☆ Star</button>
              <button class="detail-action" id="detailActivity" type="button">↕ Move</button>
              <button class="detail-action" id="detailRestart" data-control="restart" type="button">↻ Restart</button>
              <button class="detail-action detail-action--danger" id="detailStop" type="button">■ Stop</button>
            </div>
          </section>
          <section class="doc-viewer" id="docViewer" aria-live="polite">
            <div class="doc-viewer__bar"><span>Project Studio readme</span><button class="detail-action" type="button" id="docClose">Hide</button></div>
            <pre id="docContent"></pre>
          </section>
        </div>
      </div>
    </article>
  </section>
  <dialog id="membership" class="project-onboarding">
    <h2>Link app folder</h2>
    <label>Project<select id="membershipCode"></select></label>
    <p role="status" id="membershipMessage"></p>
    <button type="button" id="membershipCancel">Close</button>
    <button type="button" id="membershipApply">Review</button>
  </dialog>
  <datalist id="categoryOptions">{category_options}</datalist>
  <dialog id="launchTarget" aria-labelledby="targetTitle">
    <button type="button" class="detail-close" aria-label="Close" id="targetClose">×</button>
    <small id="targetApp"></small>
    <h2 id="targetTitle">Open app</h2>
    <div id="targetChoices"></div>
    <button type="button" class="deployment-edit" id="targetEdit">Edit launch links</button>
    <form id="targetForm" hidden>
      <label for="targetEnvironment">Environment</label>
      <select id="targetEnvironment"><option value="deployed">Deployed</option><option value="staging">Staging</option></select>
      <label for="targetUrl">HTTPS address</label>
      <input id="targetUrl" type="url" required maxlength="2048" placeholder="https://example.org/app" autocomplete="off">
      <p>Use the public HTTPS address. Saving a link won’t publish or start the app.</p>
      <p id="targetError" role="alert"></p>
      <div><button type="button" id="targetRemove">Remove link</button>
      <button class="detail-launch" type="submit">Save link</button></div>
    </form>
  </dialog>
  <dialog id="categoriesDialog" class="project-onboarding">
    <form id="categoriesForm">
      <h2>Edit primary tags</h2>
      <p>Choose a primary tag or type a new one. Unrecognized tags appear under Other. Secondary tags stay unchanged.</p>
      {category_fields or '<p>Ask Claude or Codex to register your first project.</p>'}
      <p role="status" id="categoriesMessage"></p>
      <button type="button" id="cancelCategories">Cancel</button><button type="submit">Save categories</button>
    </form>
  </dialog>
  <script type="application/json" id="studioPreferences">{json.dumps(prefs).replace('<', chr(92)+'u003c')}</script>
  <script type="application/json" id="studioData">{initial_payload}</script>
  <dialog id="projectQueue" aria-labelledby="queueTitle">
    <div class="queue-head"><h2 id="queueTitle">Manage app</h2><button type="button" id="queueClose">Done</button></div>
    <p role="status" id="queueStatus"></p><div id="queueBody"></div>
  </dialog>
{_script_tags(studio)}
</body>
</html>"""
