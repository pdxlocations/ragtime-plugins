"""KC2G Next's hourly short-path planner, shared by maps and favorites."""

from dataclasses import dataclass, field
import json
import math
import threading
import time
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from ragtime_plugin import globus
from . import VERSION
from .charts import BASE

BANDS = {
    '10m': 28.85,
    '12m': 24.94,
    '15m': 21.225,
    '17m': 18.118,
    '20m': 14.175,
    '30m': 10.12,
    '40m': 7.15,
    '60m': 5.33,
    '80m': 3.65,
    '160m': 1.9,
}
RANGES = [
    (28, 29.7),
    (24.89, 24.99),
    (21, 21.45),
    (18.068, 18.168),
    (14, 14.35),
    (10.1, 10.15),
    (7, 7.3),
    (5.25, 5.45),
    (3.5, 4),
    (1.8, 2),
]
# Mirror Next's default SSB (usable) station, not the physical radio.
PARAMS = dict(txant='ISOTROPIC', rxant='ISOTROPIC', rxnoise='RESIDENTIAL', snrr=6, bw=3000, smooth=1)
MAX_JSON = 1024 * 1024


@dataclass(frozen=True)
class Cell:
    bcr: float
    pop: float | None
    pr: float | None


@dataclass(frozen=True)
class Prediction:
    timestamp: int
    cells: dict
    muf: dict[str, float] = field(default_factory=dict)

    def mhz(self, key='opmuf'):
        value = self.muf.get(key)
        return f'{value:.1f}' if value is not None else '—'


@dataclass(frozen=True)
class PathForecast:
    timestamp: int
    forecast: tuple[Prediction, ...]


def number(value):
    return type(value) in (int, float) and math.isfinite(value)


def percent(value):
    return value if number(value) and 0 <= value <= 100 else None


def parse_prediction(data, now, run=None):
    if not isinstance(data, dict) or data.get('error'):
        raise ValueError('Invalid KC2G Next prediction')
    info, bands, table = (data.get(k) for k in ('run_info', 'bands', 'table'))
    if not isinstance(info, dict) or not isinstance(bands, list) or not isinstance(table, list):
        raise ValueError('Incomplete planner response')
    start = info.get('target_time')
    if type(start) is not int or abs(start - now) > 3600:
        raise ValueError('Path prediction is out of date')
    if run and (info.get('run_id'), start) != run:
        raise ValueError('Planner returned a different run')
    # KC2G indexes both MUF and band cells by UTC hour, except the final +24 h slot.
    slots = [(start // 3600 + i) % 24 for i in range(24)] + [24]
    muf = data.get('muf')
    hours = []
    for i, slot in enumerate(slots):
        entry = muf[slot] if isinstance(muf, list) and slot < len(muf) else None
        values = {}
        if isinstance(entry, dict):
            for key in ('opmuf', 'muf10', 'muf50', 'muf90'):
                value = entry.get(key)
                if number(value) and 0 < value <= 150:
                    values[key] = value
        hours.append(Prediction(start + 3600 * i, {}, values))
    for band, row in zip(bands, table, strict=True):
        if not isinstance(band, list) or len(band) < 2 or not isinstance(row, list):
            raise ValueError('Invalid planner band')
        name, freq = band[:2]
        if name not in BANDS or freq != BANDS[name]:
            continue
        for slot, hour in zip(slots, hours, strict=True):
            cell = row[slot] if slot < len(row) else None
            if not isinstance(cell, dict) or percent(cell.get('bcr')) is None:
                continue
            # Next suppresses weak cells visually but still supplies real numbers.
            pr = cell.get('pr')
            hour.cells[freq] = Cell(cell['bcr'], percent(cell.get('pop')), pr if number(pr) else None)
    if not any(h.cells for h in hours):
        raise ValueError('No usable planner data')
    return PathForecast(start, tuple(hours))


def read(path):
    request = Request(
        BASE + path, headers={'User-Agent': f'ragtime-prop/{VERSION}', 'Accept': 'application/json'}
    )
    with urlopen(request, timeout=30) as response:
        if not response.geturl().startswith(BASE + '/'):
            raise ValueError('Prediction redirected to an unexpected host')
        data = response.read(MAX_JSON + 1)
    if len(data) > MAX_JSON:
        raise ValueError('Path prediction is too large')
    return json.loads(data)


_lock = threading.Lock()
_latest = None


def latest():
    global _latest
    with _lock:
        if _latest and time.monotonic() < _latest[0]:
            return _latest[1]
        info = read('/api/latest_run.json')
        run = info['run_id'], info['target_time']
        if not all(type(n) is int for n in run) or abs(run[1] - time.time()) > 3600:
            raise ValueError('Invalid KC2G Next run')
        _latest = time.monotonic() + 300, run
        return run


def fetch_path(home, remote, power=100):
    home, remote = globus.tidy_locator(home), globus.tidy_locator(remote)
    if not home or not remote:
        raise ValueError('Both stations need a Maidenhead locator')
    run = latest()
    query = urlencode(dict(PARAMS, txpow=power, txloc=home, rxloc=remote, run_id=run[0]))
    return parse_prediction(read('/hfprop/planner.json?' + query), time.time(), run)


def reliability(hours, freq, ts=None):
    for hour in hours:
        if ts is None or hour.timestamp == ts:
            cell = hour.cells.get(freq)
            return cell.bcr if cell else None


def display(value):
    return '—' if value is None else f'{value:.1f}%'
