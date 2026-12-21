"""Read-only, bounded HTTPS adapters for opt-in observations and space weather."""

import json
import math
import re
import struct
import xml.etree.ElementTree as ET
import zlib
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

from . import VERSION
from .forecast import BANDS

NOAA = 'https://services.swpc.noaa.gov/'
PSK = 'https://retrieve.pskreporter.info/query?'
WSPR = 'https://db1.wspr.live/?'
LIMIT = 3 * 1024 * 1024


def read(url):
    req = Request(
        url,
        headers={
            'User-Agent': f'ragtime-prop/{VERSION} (+https://github.com/pdxlocations/ragtime-plugins)'
        },
    )
    with urlopen(req, timeout=15) as response:
        target = urlsplit(response.geturl())
        if target.scheme != 'https' or target.hostname != urlsplit(url).hostname:
            raise ValueError('Unexpected feed redirect')
        data = response.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise ValueError('Feed too large')
    return data.decode('utf-8')


def spots(source, home):
    grid = home[:4].upper()
    if not re.fullmatch('[A-R]{2}[0-9]{2}', grid):
        raise ValueError('Invalid grid')
    if source == 'WSPR':
        query = (
            'SELECT toUnixTimestamp(time),tx_loc,rx_loc,frequency FROM wspr.rx '
            'WHERE time > now()-INTERVAL 1 HOUR AND '
            f"(startsWith(rx_loc,'{grid}') OR startsWith(tx_loc,'{grid}')) "
            'ORDER BY time DESC LIMIT 5000 FORMAT JSONCompact'
        )
        rows = json.loads(read(WSPR + urlencode({'query': query})))['data']
    else:
        xml = read(
            PSK + urlencode(dict(callsign=grid, modify='grid', flowStartSeconds=-3600, rptlimit=500))
        )
        if '<!DOCTYPE' in xml.upper():
            raise ValueError('Unexpected PSK Reporter document')
        root = ET.fromstring(xml)
        if root.tag != 'receptionReports' or root.find('error') is not None:
            raise ValueError('PSK Reporter rejected the request')
        rows = [
            (
                e.get('flowStartSeconds'),
                e.get('senderLocator'),
                e.get('receiverLocator'),
                e.get('frequency'),
            )
            for e in root.iter('receptionReport')
        ]
    out = []
    for ts, tx, rx, hz in rows:
        try:
            ts, mhz = int(ts), float(hz) / 1e6
        except (ValueError, TypeError):
            continue
        if not 1.8 <= mhz <= 29.7:
            continue
        tx, rx = (tx or '')[:4].upper(), (rx or '')[:4].upper()
        other = rx if tx == grid else tx if rx == grid else ''
        if not re.fullmatch('[A-R]{2}[0-9]{2}', other):
            other = ''
        out.append((ts, mhz, other))
    return out


def counts(rows, remote, now):
    out = {name: [0, 0] for name in BANDS}
    ranges = [
        (28, 29.7),
        (24.89, 24.99),
        (21, 21.45),
        (18.068, 18.168),
        (14, 14.35),
        (10.1, 10.15),
        (7, 7.3),
        (3.5, 4),
        (1.8, 2),
    ]
    for ts, mhz, other in rows:
        if not now - 3600 <= ts <= now:
            continue
        for name, (low, high) in zip(BANDS, ranges, strict=True):
            if low <= mhz <= high:
                out[name][0] += 1
                if remote and other == remote[:4].upper():
                    out[name][1] += 1
                break
    return out


def solar():
    def fetch(path):
        try:
            data = read(NOAA + path)
            if path.endswith('.txt'):
                day = [line.split() for line in data.splitlines() if re.match(r'^\d{4} ', line)][-1]
                date = '-'.join(day[:3])
                if 'solar' in path:
                    return [('F10.7 · sfu', day[3], date), ('Sunspots', day[4], date)]
                return [('Planetary A', day[-9], date)]
            data = json.loads(data)
            if 'xrays' in path:
                x = next(d for d in reversed(data) if d['energy'] == '0.1-0.8nm' and d.get('flux'))
                flux = x['flux']
                exponent = max(-8, min(-4, math.floor(math.log10(flux))))
                value = 'ABCMX'[exponent + 8] + f'{flux / 10**exponent:.1f}'
                return [('GOES X-ray', value, x['time_tag'][:16].replace('T', ' '))]
            return [('Kp', str(data[-1]['Kp']), data[-1]['time_tag'][:16].replace('T', ' '))]
        except Exception:
            return []

    with ThreadPoolExecutor(4) as pool:
        values = [
            v
            for group in pool.map(
                fetch,
                [
                    'text/daily-solar-indices.txt',
                    'text/daily-geomagnetic-indices.txt',
                    'products/noaa-planetary-k-index.json',
                    'json/goes/primary/xrays-6-hour.json',
                ],
            )
            for v in group
            if not v[1].startswith('-')
        ]
    if not values:
        raise ValueError('NOAA indices unavailable')
    return values


def png(width, height, rows):
    def chunk(name, data):
        return struct.pack('>I', len(data)) + name + data + struct.pack('>I', zlib.crc32(name + data))

    pixels = b''.join(b'\0' + bytes(row) for row in rows)
    return (
        b'\x89PNG\r\n\x1a\n'
        + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 6, 0, 0, 0))
        + chunk(b'IDAT', zlib.compress(pixels))
        + chunk(b'IEND', b'')
    )


def layer(kind):
    if kind == 'aurora':
        data = json.loads(read(NOAA + 'json/ovation_aurora_latest.json'))
        valid = data['Forecast Time'][:16].replace('T', ' ')
        rows = [bytearray(360 * 4) for _ in range(180)]
        for lon, lat, level in data['coordinates']:
            if not -90 < lat <= 90 or level < 5:
                continue
            x = (lon + 180) % 360 * 4
            rows[90 - lat][x : x + 4] = bytes(
                (110 if level < 40 else 246, 20, 235, min(205, 45 + int(level * 2)))
            )
        image = png(360, 180, rows)
        label = 'Aurora · violet 5+ / pink 40+'
    else:
        text = read(NOAA + 'text/drap_global_frequencies.txt')
        valid = re.search(r'Valid At\s*:\s*([0-9-]+ [0-9:]+)', text)[1]
        rows = []
        for line in text.splitlines():
            if '|' not in line:
                continue
            lat, data = line.split('|')
            values = list(map(float, data.split()))
            if int(lat) != 89 - len(rows) * 2 or len(values) != 90:
                raise ValueError('Unexpected D-RAP grid')
            row = bytearray()
            for val in values:
                row.extend(
                    (240, 120 if val < 10 else 20, 12, min(200, 50 + int(val * 8)) if val > 0 else 0)
                )
            rows.append(row)
        if len(rows) != 90:
            raise ValueError('Incomplete D-RAP grid')
        image = png(90, 90, rows)
        label = 'D-RAP · orange >0 / red ≥10 MHz'
    age = (
        datetime.now(timezone.utc)
        - datetime.strptime(valid, '%Y-%m-%d %H:%M').replace(tzinfo=timezone.utc)
    ).total_seconds()
    if abs(age) > 3 * 3600:
        raise ValueError('Stale NOAA layer')
    return image, label + ' · ' + valid + ' UTC'
