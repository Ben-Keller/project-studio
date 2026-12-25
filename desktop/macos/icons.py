"""Render macOS application icons from launcher themes."""
from __future__ import annotations

import math
import shutil
import struct
import zlib
from pathlib import Path

from app.launchers import IconTheme


def _hex_rgb(value: str) -> tuple[int, int, int]:
    text = value.strip().lstrip("#")
    if len(text) != 6:
        return (70, 184, 242)
    return (int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16))


def _mix(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    t = max(0.0, min(1.0, t))
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def _blend(buf: bytearray, size: int, x: int, y: int, rgb: tuple[int, int, int], alpha: float) -> None:
    if x < 0 or y < 0 or x >= size or y >= size or alpha <= 0:
        return
    a = max(0, min(255, int(alpha * 255)))
    idx = (y * size + x) * 4
    inv = 255 - a
    buf[idx] = (rgb[0] * a + buf[idx] * inv) // 255
    buf[idx + 1] = (rgb[1] * a + buf[idx + 1] * inv) // 255
    buf[idx + 2] = (rgb[2] * a + buf[idx + 2] * inv) // 255
    buf[idx + 3] = min(255, a + (buf[idx + 3] * inv) // 255)


def _circle(buf: bytearray, size: int, cx: float, cy: float, radius: float, rgb: tuple[int, int, int], alpha: float) -> None:
    min_x = max(0, int(cx - radius - 1))
    max_x = min(size - 1, int(cx + radius + 1))
    min_y = max(0, int(cy - radius - 1))
    max_y = min(size - 1, int(cy + radius + 1))
    r2 = radius * radius
    edge = max(1.0, radius * 0.08)
    for y in range(min_y, max_y + 1):
        for x in range(min_x, max_x + 1):
            dist2 = (x + 0.5 - cx) ** 2 + (y + 0.5 - cy) ** 2
            if dist2 > (radius + edge) ** 2:
                continue
            if dist2 <= r2:
                coverage = 1.0
            else:
                coverage = max(0.0, 1.0 - (math.sqrt(dist2) - radius) / edge)
            _blend(buf, size, x, y, rgb, alpha * coverage)


def _line(
    buf: bytearray,
    size: int,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    width: float,
    rgb: tuple[int, int, int],
    alpha: float,
) -> None:
    length = max(1.0, math.hypot(x2 - x1, y2 - y1))
    steps = max(1, int(length / max(1.0, width * 0.45)))
    for i in range(steps + 1):
        t = i / steps
        _circle(buf, size, x1 + (x2 - x1) * t, y1 + (y2 - y1) * t, width / 2, rgb, alpha)


def _polygon(
    buf: bytearray,
    size: int,
    points: tuple[tuple[float, float], ...],
    rgb: tuple[int, int, int],
    alpha: float,
) -> None:
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    min_x, max_x = max(0, int(min(xs))), min(size - 1, int(max(xs)))
    min_y, max_y = max(0, int(min(ys))), min(size - 1, int(max(ys)))
    for y in range(min_y, max_y + 1):
        for x in range(min_x, max_x + 1):
            inside = False
            j = len(points) - 1
            for i, point in enumerate(points):
                xi, yi = point
                xj, yj = points[j]
                if ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-6) + xi):
                    inside = not inside
                j = i
            if inside:
                _blend(buf, size, x, y, rgb, alpha)


def _ring(buf: bytearray, size: int, cx: float, cy: float, radius: float, width: float, rgb: tuple[int, int, int], alpha: float) -> None:
    segments = 92
    previous = None
    for i in range(segments + 1):
        angle = math.tau * i / segments
        point = (cx + math.cos(angle) * radius, cy + math.sin(angle) * radius)
        if previous:
            _line(buf, size, previous[0], previous[1], point[0], point[1], width, rgb, alpha)
        previous = point


def _render_icon(size: int, theme: IconTheme) -> bytearray:
    primary = _hex_rgb(theme.primary)
    secondary = _hex_rgb(theme.secondary)
    accent = _hex_rgb(theme.accent)
    white = (245, 252, 255)
    dark = _mix(secondary, (0, 0, 0), 0.34)
    buf = bytearray(size * size * 4)
    radius = size * 0.22
    center = (size / 2, size / 2)

    for y in range(size):
        for x in range(size):
            px, py = x + 0.5, y + 0.5
            corner_x = min(px, size - px)
            corner_y = min(py, size - py)
            if corner_x < radius and corner_y < radius:
                dist = math.hypot(radius - corner_x, radius - corner_y)
                if dist > radius:
                    continue
                coverage = max(0.0, min(1.0, radius - dist + 1.0))
            else:
                coverage = 1.0
            diagonal = (x + y) / (2 * max(1, size - 1))
            radial = math.hypot((x - center[0]) / size, (y - center[1]) / size)
            color = _mix(primary, secondary, diagonal * 0.72)
            color = _mix(color, dark, max(0.0, radial - 0.15) * 0.58)
            idx = (y * size + x) * 4
            buf[idx : idx + 4] = bytes((*color, int(255 * coverage)))

    _circle(buf, size, size * 0.22, size * 0.16, size * 0.18, white, 0.16)
    _circle(buf, size, size * 0.78, size * 0.82, size * 0.26, accent, 0.18)
    _ring(buf, size, center[0], center[1], size * 0.35, size * 0.018, white, 0.10)

    motif = theme.motif
    if motif in {"network", "constellation"}:
        pts = (
            (size * 0.26, size * 0.34),
            (size * 0.48, size * 0.22),
            (size * 0.74, size * 0.42),
            (size * 0.58, size * 0.70),
            (size * 0.30, size * 0.66),
        )
        for a, b in ((0, 1), (1, 2), (2, 3), (3, 4), (4, 0), (1, 3)):
            _line(buf, size, pts[a][0], pts[a][1], pts[b][0], pts[b][1], size * 0.025, accent, 0.74)
        for i, pt in enumerate(pts):
            _circle(buf, size, pt[0], pt[1], size * (0.055 if i in {1, 3} else 0.045), white if i in {1, 3} else accent, 0.96)
    elif motif == "waves":
        for row in range(3):
            y = size * (0.36 + row * 0.13)
            previous = None
            for i in range(50):
                x = size * (0.18 + i * 0.013)
                point = (x, y + math.sin(i * 0.45 + row * 0.7) * size * 0.035)
                if previous:
                    _line(buf, size, previous[0], previous[1], point[0], point[1], size * 0.03, accent if row != 1 else white, 0.80)
                previous = point
    elif motif == "palette":
        _ring(buf, size, center[0], center[1], size * 0.28, size * 0.045, white, 0.70)
        for angle, color in ((-0.7, accent), (1.2, white), (2.9, primary)):
            _circle(buf, size, center[0] + math.cos(angle) * size * 0.18, center[1] + math.sin(angle) * size * 0.18, size * 0.078, color, 0.92)
    elif motif == "bridge":
        _line(buf, size, size * 0.20, size * 0.62, size * 0.80, size * 0.62, size * 0.035, white, 0.68)
        for x in (0.30, 0.50, 0.70):
            _line(buf, size, size * x, size * 0.62, size * x, size * 0.42, size * 0.024, accent, 0.78)
        _ring(buf, size, size * 0.34, size * 0.43, size * 0.11, size * 0.025, accent, 0.86)
        _ring(buf, size, size * 0.66, size * 0.43, size * 0.11, size * 0.025, white, 0.72)
    elif motif == "koala":
        _circle(buf, size, size * 0.32, size * 0.36, size * 0.15, accent, 0.76)
        _circle(buf, size, size * 0.68, size * 0.36, size * 0.15, accent, 0.76)
        _circle(buf, size, size * 0.50, size * 0.50, size * 0.25, white, 0.74)
        _circle(buf, size, size * 0.42, size * 0.48, size * 0.035, dark, 0.92)
        _circle(buf, size, size * 0.58, size * 0.48, size * 0.035, dark, 0.92)
        _circle(buf, size, size * 0.50, size * 0.58, size * 0.06, dark, 0.82)
    elif motif in {"globe", "radar"}:
        _ring(buf, size, center[0], center[1], size * 0.28, size * 0.032, white, 0.72)
        _line(buf, size, size * 0.22, center[1], size * 0.78, center[1], size * 0.019, accent, 0.62)
        _line(buf, size, center[0], size * 0.22, center[0], size * 0.78, size * 0.019, accent, 0.62)
        _ring(buf, size, center[0], center[1], size * 0.17, size * 0.018, accent, 0.48)
        if motif == "radar":
            _line(buf, size, center[0], center[1], size * 0.73, size * 0.32, size * 0.026, accent, 0.84)
            _circle(buf, size, size * 0.73, size * 0.32, size * 0.052, accent, 0.95)
    elif motif == "bars":
        for i, height in enumerate((0.26, 0.38, 0.22, 0.48)):
            x1 = size * (0.25 + i * 0.13)
            _line(buf, size, x1, size * 0.68, x1, size * (0.68 - height), size * 0.07, accent if i % 2 else white, 0.78)
        _line(buf, size, size * 0.20, size * 0.72, size * 0.80, size * 0.72, size * 0.025, white, 0.46)
    elif motif == "moonshot":
        _circle(buf, size, size * 0.68, size * 0.30, size * 0.14, white, 0.50)
        _line(buf, size, size * 0.30, size * 0.76, size * 0.62, size * 0.42, size * 0.035, accent, 0.72)
        _polygon(
            buf,
            size,
            ((size * 0.50, size * 0.48), (size * 0.70, size * 0.38), (size * 0.61, size * 0.59)),
            white,
            0.86,
        )
        _circle(buf, size, size * 0.36, size * 0.70, size * 0.050, accent, 0.90)
    else:
        _circle(buf, size, center[0], center[1], size * 0.24, white, 0.58)
        _circle(buf, size, center[0], center[1], size * 0.12, accent, 0.90)

    return buf


def _png_bytes(size: int, rgba: bytearray) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    raw = bytearray()
    stride = size * 4
    for y in range(size):
        raw.append(0)
        raw.extend(rgba[y * stride : (y + 1) * stride])
    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(bytes(raw), 9))
    png += chunk(b"IEND", b"")
    return png


def _write_png(path: Path, size: int, rgba: bytearray) -> None:
    path.write_bytes(_png_bytes(size, rgba))


def _write_icns(path: Path, theme: IconTheme) -> None:
    # Modern .icns files can embed PNG payloads directly. Writing the small
    # container ourselves avoids macOS iconutil variability across SDK versions.
    entries = (
        (b"icp4", 16),
        (b"icp5", 32),
        (b"icp6", 64),
        (b"ic07", 128),
        (b"ic08", 256),
        (b"ic09", 512),
        (b"ic10", 1024),
    )
    payloads = [(code, _png_bytes(size, _render_icon(size, theme))) for code, size in entries]
    total_size = 8 + sum(8 + len(payload) for _, payload in payloads)
    body = bytearray(b"icns" + struct.pack(">I", total_size))
    for code, payload in payloads:
        body.extend(code)
        body.extend(struct.pack(">I", 8 + len(payload)))
        body.extend(payload)
    path.write_bytes(body)


def write_app_icon(resources_dir: Path, theme: IconTheme, icon_name: str = "AppIcon") -> bool:
    iconset = resources_dir / f"{icon_name}.iconset"
    if iconset.exists():
        shutil.rmtree(iconset)
    resources_dir.mkdir(parents=True, exist_ok=True)
    _write_icns(resources_dir / f"{icon_name}.icns", theme)
    return True
