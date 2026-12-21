"""Render KC2G Next's hourly grids on the existing equirectangular map."""

from array import array
import base64
from bisect import bisect_right
from functools import lru_cache
import gzip
import json
import math
from pathlib import Path
import struct
import sys
import threading
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from . import VERSION
from .charts import BASE, Chart, png_size
from .feeds import png
from .kc2g import BANDS, PARAMS, latest
from .planning import elevation, stamp

TITLES = {
    'muf': 'MUF (3000 km)',
    'fof2': 'foF2',
    'opmuf': 'OPMUF',
    'bcr': 'Reliability',
    'pr': 'Signal',
    'band': 'Best band',
}
LOCAL = {'opmuf', 'bcr', 'pr', 'band'}
BAND_LABELS = tuple(reversed(BANDS))
SPECTRUM = (
    '30123b',
    '4145ab',
    '4675ed',
    '39a2fc',
    '1bcfd4',
    '24eca6',
    '61fc6c',
    'a4fc3b',
    'd1e835',
    'f6c53a',
)
HEAT = (
    '192940',
    '1c60a3',
    '1984ba',
    '57a18f',
    'bec255',
    'f2c438',
    'f2a638',
    'ef8235',
    'e4502a',
    'dc2320',
)
EDGES = {
    'fof2': (2, 3, 4, 5, 6, 7, 8, 10, 12),
    'bcr': tuple(range(10, 100, 10)),
    'pr': tuple(range(-151, -102, 6)),
}
MUF_EDGES = (3.5, 5.3, 7, 10.1, 14, 18.068, 21, 24.89, 28)
WIDTH, HEIGHT = 1440, 720


def scale(kind):
    if kind == 'bcr':
        return HEAT, ('<10%',) + tuple(f'{x}%' for x in EDGES[kind])
    if kind == 'pr':
        return HEAT, tuple(f'S{i}' for i in range(10))
    if kind == 'fof2':
        return SPECTRUM, ('<2',) + tuple(map(str, EDGES[kind]))
    return SPECTRUM, BAND_LABELS


def decode(stream, run):
    def frame(limit):
        prefix = stream.read(4)
        if len(prefix) != 4:
            raise ValueError('Missing KC2G map frame')
        size = struct.unpack('<I', prefix)[0]
        if not 4 <= size <= limit:
            raise ValueError('Invalid KC2G map frame size')
        body = stream.read(size)
        if len(body) != size:
            raise ValueError('Truncated KC2G map')
        return body

    head = json.loads(frame(16384))
    res = head['res']
    if (
        res not in (1, 2)
        or head['lat0'] != -90
        or head['lng0'] != -180
        or head['nlat'] != 180 // res + 1
        or head['nlng'] != 360 // res + 1
        or head['run_info']['run_id'] != run[0]
        or head['hours'][0] != run[1]
    ):
        raise ValueError('Unexpected KC2G grid or run')
    if 'band_names' in head and tuple(head['band_names']) != BAND_LABELS:
        raise ValueError('Unknown band order')
    count = head['nlat'] * head['nlng']
    size = 4 + 2 * count * len(head['metrics'])
    if not 1 <= len(head['metrics']) <= 4 or not 1 <= len(head['hours']) <= 25:
        raise ValueError('Invalid map dimensions')
    frames = {}
    for _ in head['hours']:
        data = frame(size)
        k = struct.unpack_from('<I', data)[0]
        if (
            len(data) != size
            or k >= len(head['hours'])
            or k in frames
            or head['hours'][k] != run[1] + 3600 * k
        ):
            raise ValueError('Invalid map hour')
        frames[k] = data
    return head, frames


@lru_cache(maxsize=4)
def download(run, product, params):
    query = urlencode(dict(params, run_id=run[0], first=0))
    req = Request(
        BASE + '/hfprop/' + product + '24.bin?' + query,
        headers={'Accept-Encoding': 'gzip', 'User-Agent': f'ragtime-prop/{VERSION}'},
    )
    with urlopen(req, timeout=30) as response:
        if not response.geturl().startswith(BASE + '/'):
            raise ValueError('Unexpected map redirect')
        source = (
            gzip.GzipFile(fileobj=response)
            if response.headers.get('Content-Encoding') == 'gzip'
            else response
        )
        return decode(source, run)


def metric(head, frame, key):
    count = head['nlat'] * head['nlng']
    for i, m in enumerate(head['metrics']):
        if m['name'] == key:
            offset = 4 + i * count * 2
            values = array('h', frame[offset : offset + count * 2])
            if sys.byteorder != 'little':
                values.byteswap()
            return values, m['scale']
    raise ValueError('Missing map metric ' + key)


def frequency_sampler(head, frame, kind):
    """Sample the same south-first, dateline-inclusive grid as the raster."""
    if kind not in ('muf', 'opmuf', 'fof2'):
        return None
    values, factor = metric(head, frame, 'mufd' if kind == 'muf' else kind)
    cols, rows = head['nlng'], head['nlat']
    missing = head['missing']

    def sample(lat, lon):
        x = (lon + 180) % 360 * (cols - 1) / 360
        y = (lat + 90) * (rows - 1) / 180
        i, j = min(int(x), cols - 2), min(int(y), rows - 2)
        u, t = x - i, y - j
        k = j * cols + i
        a, b, c, d = values[k], values[k + 1], values[k + cols], values[k + cols + 1]
        if missing in (a, b, c, d):
            return None
        return factor * ((a * (1 - u) + b * u) * (1 - t) + (c * (1 - u) + d * u) * t)

    return sample


def raster(head, frame, kind):
    values, factor = metric(head, frame, 'mufd' if kind == 'muf' else kind)
    colors = [bytes.fromhex(hexcode + 'ff') for hexcode in scale(kind)[0]]
    limits = [edge / factor for edge in EDGES.get(kind, MUF_EDGES)]
    cols, rows = head['nlng'], head['nlat']
    missing = head['missing']
    empty = bytes.fromhex('192940ff')
    categorical = kind == 'band'
    if categorical:
        confidence, multiplier = metric(head, frame, 'bcr')
        fades = [[rgb[:3] + bytes([alpha]) for alpha in range(256)] for rgb in colors]
    # Interpolate in geographic space, before applying the discrete palette.
    xs = [divmod((i + 0.5) * (cols - 1) / WIDTH, 1) for i in range(WIDTH)]
    xs = [(int(j), t) for j, t in xs]

    def pixels():
        for y in range(HEIGHT):
            v = (HEIGHT - 0.5 - y) * (rows - 1) / HEIGHT
            base = int(v) * cols
            t = v - int(v)
            line = bytearray()
            for j, u in xs:
                k = base + j
                a, b, c, d = values[k], values[k + 1], values[k + cols], values[k + cols + 1]
                if missing in (a, b, c, d):
                    color = empty
                elif categorical:
                    # Vote by area, never average band numbers.
                    if a == b == c == d:
                        band = a
                    else:
                        votes = {}
                        for n, weight in (
                            (a, (1 - u) * (1 - t)),
                            (b, u * (1 - t)),
                            (c, (1 - u) * t),
                            (d, u * t),
                        ):
                            votes[n] = votes.get(n, 0) + weight
                        band = max(votes, key=votes.get)
                    bcr = multiplier * (
                        (confidence[k] * (1 - u) + confidence[k + 1] * u) * (1 - t)
                        + (confidence[k + cols] * (1 - u) + confidence[k + cols + 1] * u) * t
                    )
                    color = (
                        fades[band][max(0, min(255, round((bcr - 10) * 255 / 40)))]
                        if 0 <= band < 10
                        else empty
                    )
                else:
                    value = (a + (b - a) * u) * (1 - t) + (c + (d - c) * u) * t
                    color = colors[bisect_right(limits, value)]
                line.extend(color)
            yield line

    return png(WIDTH, HEIGHT, pixels())


@lru_cache(maxsize=1)
def linework():
    atlas = json.loads(Path(__file__).with_name('countries-50m.json').read_bytes())
    sx, sy = atlas['transform']['scale']
    dx, dy = atlas['transform']['translate']
    coast = set()

    def collect(parts):
        if isinstance(parts, int):
            coast.add(parts if parts >= 0 else ~parts)
        else:
            for part in parts:
                collect(part)

    for geometry in atlas['objects']['land']['geometries']:
        collect(geometry['arcs'])
    paths = [[], []]
    for i, arc in enumerate(atlas['arcs']):
        x = y = 0
        points = []
        for a, b in arc:
            if points and abs(a * sx) > 180:
                paths[i in coast].append('M' + ' '.join(points))
                points = []
            x += a
            y += b
            points.append(f'{(x * sx + dx + 180) * 4:.1f},{(90 - y * sy - dy) * 4:.1f}')
        paths[i in coast].append('M' + ' '.join(points))
    return (
        '<g fill="none"><path d="'
        + ''.join(paths[1])
        + '" stroke="#def1ff" stroke-width="2.5" stroke-opacity=".48"/></g>'
        + ''.join(
            f'<path d="{"".join(group)}" fill="none" stroke="#081428" stroke-opacity="{alpha}" stroke-width="{width}"/>'
            for group, alpha, width in zip(paths, (0.45, 0.85), (0.68, 1.18), strict=True)
        )
    )


def night(ts):
    # Solar direction from three orthogonal locations, then solve elevation=0.
    x, y, z = (math.sin(math.radians(elevation(ts, *p))) for p in ((0, 0), (0, 90), (90, 0)))
    points = []
    for px in range(WIDTH + 1):
        lon = math.radians(px / 4 - 180)
        lat = math.atan(-(x * math.cos(lon) + y * math.sin(lon)) / (z or 1e-10))
        points.append(f'{px},{360 - 4 * math.degrees(lat):.1f}')
    edge = HEIGHT if z >= 0 else 0
    curve = ' '.join(points)
    return (
        f'<polygon points="0,{edge} {curve} {WIDTH},{edge}" fill="#071329" opacity=".32"/>'
        f'<polyline points="{curve}" fill="none" stroke="white" stroke-opacity=".76" stroke-width="1.2"/>'
    )


_lock = threading.Lock()


def fetch(kind, hour, home, band, power):
    import resvg_py

    params = {}
    product = 'muf'
    if kind in LOCAL:
        if not home:
            raise ValueError('Set your home grid in Ragtime to use this map.')
        product = 'best' if kind == 'band' else 'area'
        params = dict(PARAMS, txloc=home, txpow=power, res=2)
        if product == 'area':
            params['freq'] = BANDS[band]
    # A single download covers all hours and related layers.
    with _lock:
        head, frames = download(latest(), product, tuple(params.items()))
    if hour not in frames:
        raise ValueError('No map for this hour')
    ts = head['hours'][hour]
    data = base64.b64encode(raster(head, frames[hour], kind)).decode()
    graticule = ''.join(f'M{x} 0v720' for x in range(120, WIDTH, 120)) + ''.join(
        f'M0 {y}h1440' for y in range(120, HEIGHT, 120)
    )
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 1440 720">
    <rect width="1440" height="720" fill="#192940"/>
    <image width="1440" height="720" xlink:href="data:image/png;base64,{data}"/>
    {night(ts)}
    <path d="{graticule}" stroke="#102448" opacity=".26" fill="none" stroke-width=".7"/>
    {linework()}</svg>'''
    image = resvg_py.svg_to_bytes(svg_string=svg, width=1800)
    width, height = png_size(image)
    return Chart(image, width, height, stamp(ts) + ' UTC', legend=scale(kind),
                 mhz_at=frequency_sampler(head, frames[hour], kind))


def legend(canvas, kind, chart, band, power):
    colors, labels = chart.legend
    top = canvas.height - 48
    step = canvas.width / len(colors)
    canvas.pen(None)
    canvas.brush('#101e31')
    canvas.rect(0, top, canvas.width, 48)
    title = TITLES[kind]
    if kind in ('bcr', 'pr'):
        title += ' · ' + band
    if kind in LOCAL:
        title += f' · {power:g} W SSB'
    if chart.mhz_at:
        title += ' · MHz'
    canvas.text_colour('#edf4ff')
    canvas.font(11, bold=True)
    canvas.text(8, top + 11, title, 'w')
    canvas.font(11)
    canvas.text(canvas.width - 8, top + 11, chart.fetched, 'e')
    for i, (color, name) in enumerate(zip(colors, labels, strict=True)):
        canvas.brush('#' + color)
        canvas.rect(step * i, top + 21, step + 0.2, 9)
        canvas.text(step * (i + 0.5), top + 39, name, 'c')
