"""Shared top-level navigation for every Studio page and its loading screen."""
from urllib.parse import parse_qs, urlsplit

VIEWS = (
    ('Studio', '/?mode=studio'),
    ('Portfolio', '/?mode=portfolio'),
    ('Directory', '/directory'),
    ('Deliverables', '/deliverables'),
    ('Keys', '/credentials'),
)


def current_view(url, default='Studio'):
    route = urlsplit(url)
    if route.path in ('/', '/index.html'):
        mode = parse_qs(route.query).get('mode', [''])[0]
        return {'studio': 'Studio', 'portfolio': 'Portfolio'}.get(mode, default)
    return next((label for label, href in VIEWS if href == route.path), None)


def header(active, tools=''):
    links = []
    for label, href in VIEWS:
        mode = f' data-app-mode="{label.lower()}"' if label in ('Studio', 'Portfolio') else ''
        current = ' aria-current="page"' if label == active else ''
        links.append(f'<a href="{href}"{mode}{current}>{label}</a>')
    return (
        '<header class="studio-header">'
        '<a class="brand" href="/?mode=studio"><p>Local development</p><h1>Project Studio</h1></a>'
        '<nav class="mode-nav" aria-label="Project Studio">' + ''.join(links) + '</nav>'
        '<div class="header-tools"><button type="button" id="studioFind" title="Find projects and actions" '
        'aria-label="Search Studio" aria-keyshortcuts="Meta+K Control+K" aria-haspopup="dialog">⌘ K</button>'
        + tools + '</div></header><script src="/project-studio-assets/search.js" defer></script>'
    )
