"""PSK Reporter DATA2G observations. No station details leave the plugin."""

from dataclasses import dataclass
import gzip
import json
import math
import re
import xml.etree.ElementTree as ET
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

from ragtime_plugin.globus import tidy_locator

HOST = 'retrieve.pskreporter.info'
LIMIT = 2000
MAX_BYTES = 4 * 1024 * 1024
DAY = 86400
RETENTION = 2 * DAY
BANDS = {
    '160m': (1.8, 2),
    '80m': (3.5, 4),
    '60m': (5.25, 5.45),
    '40m': (7, 7.3),
    '30m': (10.1, 10.15),
    '20m': (14, 14.35),
    '17m': (18.068, 18.168),
    '15m': (21, 21.45),
    '12m': (24.89, 24.99),
    '10m': (28, 29.7),
    '6m': (50, 54),
    '4m': (70, 71),
    '2m': (144, 148),
    '70cm': (420, 450),
}


def centre(grid):
    lat = 10 * (ord(grid[1]) - 65) - 90 + int(grid[3])
    lon = 20 * (ord(grid[0]) - 65) - 180 + 2 * int(grid[2])
    if len(grid) == 4:
        return lat + 0.5, lon + 1
    return lat + (ord(grid[5]) - 97 + 0.5) / 24, lon + (ord(grid[4]) - 97 + 0.5) / 12


@dataclass(frozen=True)
class Spot:
    time: int
    tx: str
    rx: str
    hz: int
    tx_grid: str
    rx_grid: str
    snr: str

    @property
    def band(self):
        return next((b for b, (lo, hi) in BANDS.items() if lo <= self.hz / 1e6 <= hi), 'Other')

    @property
    def distance(self):
        if not self.tx_grid or not self.rx_grid:
            return None
        a, b = map(math.radians, centre(self.tx_grid))
        c, d = map(math.radians, centre(self.rx_grid))
        h = math.sin((a - c) / 2) ** 2 + math.cos(a) * math.cos(c) * math.sin((b - d) / 2) ** 2
        return round(12742 * math.asin(math.sqrt(min(1, h))))


def parse(data):
    if len(data) > MAX_BYTES or b'<!DOCTYPE' in data.upper() or b'\0' in data:
        raise ValueError('Invalid or oversized feed')
    root = ET.fromstring(data)
    if root.tag != 'receptionReports' or root.find('.//error') is not None:
        raise ValueError('PSK Reporter rejected the query')
    reports = root.findall('receptionReport')
    return merge(filter(None, map(report, reports))), len(reports) >= LIMIT


def report(item):
    if item.get('mode', '').upper() != 'DATA2G':
        return None
    tx, rx = (item.get(key + 'Callsign', '').strip().upper() for key in ('sender', 'receiver'))
    if not all(re.fullmatch(r'[A-Z0-9/.-]{1,24}', call) for call in (tx, rx)):
        return None
    try:
        ts, hz = int(item.get('flowStartSeconds', '')), int(item.get('frequency', ''))
    except ValueError:
        return None
    if not (0 < ts < 10**11 and 0 < hz < 10**11):
        return None
    grids = [tidy_locator(item.get(key + 'Locator', '')[:6]) for key in ('sender', 'receiver')]
    raw = item.get('sNR', item.get('snr', ''))
    snr = f'{int(raw):+d}' if re.fullmatch(r'[+-]?[0-9]{1,3}', raw) else '—'
    return Spot(ts, tx, rx, hz, *grids, snr)


def merge(reports):
    """A delayed history response must not erase a newer MQTT report."""
    rows = {}
    for row in reports:
        key = row.time, row.tx, row.rx, row.hz
        old = rows.get(key)
        if old is not None:
            row = Spot(
                *key,
                row.tx_grid or old.tx_grid,
                row.rx_grid or old.rx_grid,
                row.snr if row.snr != '—' else old.snr,
            )
        rows[key] = row
    return sorted(rows.values(), key=lambda s: s.time, reverse=True)[:LIMIT]


def read_cache(path, now):
    """Only public, validated reception records belong in the plugin cache."""
    try:
        if path.stat().st_size > MAX_BYTES:
            return []
        entries = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(entries, list):
            return []
        rows = (
            report(item)
            for item in entries[:LIMIT]
            if isinstance(item, dict) and all(isinstance(v, str) for v in item.values())
        )
        return merge(s for s in rows if s and -60 <= now - s.time <= RETENTION)
    except (OSError, ValueError, RecursionError):
        return []


def write_cache(path, rows):
    data = [
        dict(
            mode='DATA2G',
            senderCallsign=s.tx,
            receiverCallsign=s.rx,
            senderLocator=s.tx_grid,
            receiverLocator=s.rx_grid,
            sNR=s.snr,
            frequency=str(s.hz),
            flowStartSeconds=str(s.time),
        )
        for s in rows[:LIMIT]
    ]
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(data), encoding='utf-8')
    temp.replace(path)


def fetch(version):
    # PSK Reporter's "anyone" selector uses a fixed placeholder, never the user's call.
    query = urlencode(
        dict(
            modify='all',
            callsign='ZZZZZ',
            mode='DATA2G',
            flowStartSeconds=-DAY,
            rronly=1,
            nolocator=1,
            rptlimit=LIMIT,
        )
    )
    req = Request(
        'https://' + HOST + '/query?' + query,
        headers={
            'User-Agent': f'Ragtime-Spots/{version} (+https://github.com/pdxlocations/ragtime-plugins)',
            'Accept-Encoding': 'gzip',
        },
    )
    with urlopen(req, timeout=20) as response:
        dest = urlsplit(response.geturl())
        if dest.scheme != 'https' or dest.hostname != HOST:
            raise ValueError('Unexpected redirect')
        stream = (
            gzip.GzipFile(fileobj=response)
            if response.headers.get('Content-Encoding') == 'gzip'
            else response
        )
        return parse(stream.read(MAX_BYTES + 1))


def heard_by(path, now):
    """Recover only DATA2G reports Ragtime received from PSK Reporter.

    PathLog stores dial Hz. Feed::heardByEntry subtracts 1500 Hz from the
    reported signal frequency. Neither our historical call nor grid is saved.
    """
    from datetime import datetime, timezone
    import os

    if path.is_symlink() or not path.is_file():
        return []
    with path.open('rb') as source:
        size = source.seek(0, os.SEEK_END)
        source.seek(max(0, size - MAX_BYTES))
        if size > MAX_BYTES:
            source.readline(MAX_BYTES)
        lines = source.read(MAX_BYTES).splitlines()
    rows = []
    for line in lines:
        fields = line.decode('utf-8', 'replace').split('\t')
        if len(fields) < 8 or fields[7] != 'heardby' or fields[3] != 'DATA2G':
            continue
        try:
            ts = int(
                datetime.strptime(fields[0], '%Y-%m-%dT%H:%M:%SZ')
                .replace(tzinfo=timezone.utc)
                .timestamp()
            )
            if not -60 <= now - ts <= RETENTION:
                continue
            hz = int(fields[5]) + 1500
            snr = str(round(float(fields[2]))) if fields[2] else ''
        except (ValueError, OverflowError, OSError):
            continue
        row = report(
            dict(
                mode='DATA2G',
                senderCallsign='LOCAL',
                receiverCallsign=fields[1],
                receiverLocator=fields[8] if len(fields) > 8 else '',
                frequency=str(hz),
                flowStartSeconds=str(ts),
                sNR=snr,
            )
        )
        if row:
            rows.append(row)
    return merge(rows)
