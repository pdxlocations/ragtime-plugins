"""Read the time-stamped, indexed lightning density map from NOAA nowCOAST."""

from bisect import bisect_right
from datetime import datetime, timezone
import re
import struct
from urllib.parse import urlencode
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET
import zlib

from ragtime_plugin import globus

WMS = 'https://nowcoast.noaa.gov/geoserver/lightning_detection/wms?'
LAYER = 'ldn_lightning_strike_density'
WIDTH, HEIGHT = 3600, 1050
MAX_AGE = 45 * 60
MAX_BYTES = 5 * 1024 * 1024
# NOAA lightning_density legend, in order of increasing density.
PALETTE = 'ffffcc ffec78 ffff00 ffd600 ffa400 ff7800 ff4500 ff0000 bc0025 cc0066 ff00ff 800080 4000c0 0000ff 00c7ff 00a264 00ff00'.split()
STYLES = [
    ('Light', '#ffe451', 3),
    ('Moderate', '#ff922d', 4),
    ('High', '#ff493c', 5),
    ('Very high', '#f956d9', 6),
]


def request(**params):
    url = WMS + urlencode(dict(service='WMS', version='1.3.0', **params), safe=':,')
    with urlopen(
        Request(url, headers={'User-Agent': 'Ragtime-Lightning/0.1.0'}), timeout=20
    ) as response:
        data = response.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError('Oversized NOAA response')
    return data


def timestamp(xml):
    if b'<!DOCTYPE' in xml.upper() or b'\0' in xml:
        raise ValueError('Invalid NOAA capabilities')
    for layer in ET.fromstring(xml).iterfind('.//{*}Layer'):
        if layer.findtext('{*}Name') == LAYER:
            field = layer.find("{*}Dimension[@name='time']")
            if field is not None:
                return datetime.fromisoformat(
                    field.attrib['default'].replace('Z', '+00:00')
                ).astimezone(timezone.utc)
    raise ValueError('NOAA lightning layer has no time')


def pixels(png, width, height):
    """Decode just GeoServer's indexed 8-bit, unfiltered PNG. Bound expansion."""
    if not png.startswith(b'\x89PNG\r\n\x1a\n'):
        raise ValueError('Expected NOAA PNG')
    pos = 8
    chunks = {}
    compressed = bytearray()
    while True:
        length, kind = struct.unpack_from('>I4s', png, pos)
        pos += 8
        block = png[pos : pos + length]
        pos += length
        (crc,) = struct.unpack_from('>I', png, pos)
        pos += 4
        if zlib.crc32(kind + block) != crc:
            raise ValueError('Damaged NOAA image')
        if kind == b'IEND':
            break
        if kind == b'IDAT':
            compressed.extend(block)
        else:
            chunks[kind] = block
    if chunks.get(b'IHDR') != struct.pack('>IIBBBBB', width, height, 8, 3, 0, 0, 0):
        raise ValueError('Unexpected NOAA image format')
    palette = chunks[b'PLTE']
    alpha = chunks[b'tRNS']
    values = bytearray([255] * 256)
    for i in range(len(palette) // 3):
        rgb = palette[i * 3 : i * 3 + 3].hex()
        if i < len(alpha) and alpha[i] == 0:
            values[i] = 0
        elif rgb in PALETTE:
            values[i] = PALETTE.index(rgb) + 1
    size = (width + 1) * height
    decoder = zlib.decompressobj()
    data = decoder.decompress(compressed, size + 1)
    if len(data) != size or not decoder.eof or any(data[:: width + 1]):
        raise ValueError('Unsupported or incomplete NOAA raster')
    for y in range(height):
        start = y * (width + 1) + 1
        row = data[start : start + width].translate(values)
        if 255 in row:
            raise ValueError('Unknown lightning density colour')
        for match in re.finditer(b'[^\x00]', row):
            x = match.start()
            yield x, y, row[x]


def markers(samples, stamp):
    # Keep the peak at its observed pixel, never at an artificial grid centre.
    peaks = {}
    span = 30
    for x, y, level in samples:
        key = x // span, y // span
        if key not in peaks or level > peaks[key][0]:
            peaks[key] = (level, x, y)
        # Merge adjacent cells on busy days instead of dropping quieter regions.
        if len(peaks) > 180:
            span *= 2
            coarse = {}
            for (i, j), sample in peaks.items():
                cell = i // 2, j // 2
                coarse[cell] = max(sample, coarse.get(cell, sample))
            peaks = coarse
    marks = []
    for level, x, y in sorted(peaks.values()):
        name, colour, size = STYLES[bisect_right((4, 7, 11), level)]
        tip = f'{name} lightning density · NOAA · {stamp:%d %b %H:%M} UTC · 15 min'
        marks.append(
            globus.point((80 - (y + 0.5) / 10, (x + 0.5) / 10 - 180), colour=colour, size=size, tip=tip)
        )
    return marks


def fetch(previous, now):
    stamp = timestamp(request(request='GetCapabilities'))
    if not 0 <= now() - stamp.timestamp() < MAX_AGE:
        raise ValueError('NOAA observation out of date')
    if previous and stamp <= previous:
        return None
    png = request(
        request='GetMap',
        layers=LAYER,
        styles='',
        crs='CRS:84',
        bbox='-180,-25,180,80',
        width=WIDTH,
        height=HEIGHT,
        format='image/png',
        transparent='true',
        time=stamp.strftime('%Y-%m-%dT%H:%M:%SZ'),
    )
    return stamp, markers(pixels(png, WIDTH, HEIGHT), stamp)
