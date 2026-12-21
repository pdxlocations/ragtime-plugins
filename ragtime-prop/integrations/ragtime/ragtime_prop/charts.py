"""Bounded HTTPS chart download and SVG rendering; no radio operations."""
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable
import struct
import re
import math
import xml.etree.ElementTree as ET
from urllib.request import Request, urlopen

from . import VERSION
BASE = 'https://prop.kc2g.com'
CHARTS = {'muf': ('MUF · 3000 km', '/renders/current/mufd-normal-now.svg'),
          'fof2': ('foF2 · NVIS', '/renders/current/fof2-normal-now.svg')}
MAX_SVG = 12 * 1024 * 1024
MAX_PNG = 2 * 1024 * 1024

@dataclass(frozen=True)
class Chart:
    png: bytes
    width: int
    height: int
    fetched: str
    map_bounds: tuple = (0, 0, 1, 1)
    legend: tuple = ()
    mhz_at: Callable[[float, float], float | None] | None = None


def rectangle_path(d):
    """Bounds of an axis-aligned SVG rectangle, including compact m/l/h/v."""
    number = r'[-+]?(?:\d*\.\d+|\d+)(?:[eE][-+]?\d+)?'
    tokens = re.findall(number + r'|[A-Za-z]', d)
    if re.sub(number + r'|[A-Za-z]|[\s,]', '', d):
        return None
    x = y = 0.0
    points, command, index = [], None, 0
    while index < len(tokens):
        if tokens[index].isalpha():
            command = tokens[index]
            index += 1
            if command not in 'MmLlHhVvZz':
                return None
            if command in 'Zz':
                if not points:
                    return None
                x, y = points[0]
                points.append((x, y))
                command = None
                continue
        if command is None:
            return None
        count = 2 if command in 'MmLl' else 1
        values = tokens[index:index+count]
        if len(values) != count or any(t.isalpha() for t in values):
            return None
        values = list(map(float, values))
        if not all(math.isfinite(v) for v in values):
            return None
        relative = command.islower()
        if command in 'MmLl':
            if command in 'Mm' and points:
                return None
            x, y = values[0] + (x if relative else 0), values[1] + (y if relative else 0)
        elif command in 'Hh':
            x = values[0] + (x if relative else 0)
        else:
            y = values[0] + (y if relative else 0)
        points.append((round(x, 6), round(y, 6)))
        index += count
        if command in 'Mm':
            command = 'l' if relative else 'L'
    if not points:
        return None
    xs, ys = {p[0] for p in points}, {p[1] for p in points}
    if len(xs) != 2 or len(ys) != 2 or len(set(points)) != 4:
        return None
    # Opposite corners joined diagonally are not a rectangular boundary.
    if any(a[0] != b[0] and a[1] != b[1] for a, b in zip(points, points[1:]+points[:1])):
        return None
    return min(xs), min(ys), max(xs)-min(xs), max(ys)-min(ys)


def svg_map_bounds(svg):
    """Find the largest 2:1 map clipping rectangle in a Matplotlib SVG.

    Fractions of the full viewBox keep coordinates valid at any raster size.
    A missing/unrecognized rectangle fails explicitly rather than guessing
    geographic coordinates from margins, ticks or the colour legend.
    """
    root = ET.fromstring(svg)
    vx, vy, vw, vh = map(float, root.attrib['viewBox'].split())
    candidates = []
    for clip in root.iter('{http://www.w3.org/2000/svg}clipPath'):
        for node in clip:
            if node.tag.endswith('rect'):
                x, y, w, h = (float(node.get(k, '0')) for k in ('x', 'y', 'width', 'height'))
            elif node.tag.endswith('path'):
                bounds = rectangle_path(node.get('d', ''))
                if bounds is None:
                    continue
                x, y, w, h = bounds
            else:
                continue
            if (w > 0 and h > 0 and abs(w/h-2) < .02 and
                    vx <= x < x+w <= vx+vw+.01 and vy <= y < y+h <= vy+vh+.01):
                candidates.append((w*h, ((x-vx)/vw, (y-vy)/vh, w/vw, h/vh)))
    if not candidates:
        raise ValueError('Chart geographic map bounds are unavailable')
    return max(candidates)[1]


def png_size(png):
    if len(png) < 33 or png[:8] != b'\x89PNG\r\n\x1a\n' or png[12:16] != b'IHDR':
        raise ValueError('Renderer did not return a PNG')
    width, height = struct.unpack('>II', png[16:24])
    if not (1 <= width <= 4096 and 1 <= height <= 4096) or len(png) > MAX_PNG:
        raise ValueError('Chart exceeds Ragtime image limits')
    return width, height


def render_svg(svg):
    try:
        import resvg_py
    except ImportError as exc:
        import sys
        raise RuntimeError('SVG renderer unavailable for Python ' + sys.version.split()[0] +
                           '. Rebuild with scripts/setup_plugin.py and use Python 3.10+.') from exc
    # In-memory SVG: resvg does not run scripts or fetch remote resources.
    png = resvg_py.svg_to_bytes(svg_string=svg.decode('utf-8'), width=1800)
    width, height = png_size(png)
    try:
        bounds = svg_map_bounds(svg)
    except (ValueError, KeyError, ET.ParseError):
        bounds = None
    return Chart(png, width, height, datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC'),
                 bounds)


def fetch_chart(kind):
    url = BASE + CHARTS[kind][1]
    request = Request(url, headers={'User-Agent': f'ragtime-prop/{VERSION}', 'Accept': 'image/svg+xml'})
    with urlopen(request, timeout=25) as response:
        if not response.geturl().startswith(BASE + '/'):
            raise ValueError('Chart redirected to an unexpected host')
        svg = response.read(MAX_SVG + 1)
    if len(svg) > MAX_SVG:
        raise ValueError('Chart download is too large')
    return render_svg(svg)
