"""Local Globus overlay using KC2G's short-path point-to-point prediction."""
from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import math
import time
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from ragtime_plugin import globus, menu_item
from . import VERSION
from .charts import BASE

LAYER = 'prop-path-muf'
INTERVAL = 900
MAX_JSON = 1024 * 1024


@dataclass(frozen=True)
class Prediction:
    timestamp: int
    muf: float
    luf: float | None


@dataclass(frozen=True)
class PathMUF:
    mhz: float
    timestamp: int
    forecast: tuple[Prediction, ...] = ()


def parse_prediction(data, now):
    if not isinstance(data, list):
        raise ValueError('Invalid path prediction')
    samples = {}
    for row in data:
        if not isinstance(row, dict) or not isinstance(row.get('metrics'), dict):
            continue
        ts, muf = row.get('ts'), row['metrics'].get('muf_sp')
        if (type(ts) in (int, float) and math.isfinite(ts) and
                type(muf) in (int, float) and math.isfinite(muf) and 0 < muf <= 150):
            luf = row['metrics'].get('luf_sp')
            if type(luf) not in (int, float) or not math.isfinite(luf) or not 0 < luf <= 150:
                luf = None
            samples[int(ts)] = Prediction(int(ts), float(muf), luf)
    if not samples:
        raise ValueError('No short-path MUF prediction available')
    sample = min(samples.values(), key=lambda item: (abs(item.timestamp - now), item.timestamp))
    if abs(sample.timestamp - now) > 3600:
        raise ValueError('Path prediction is out of date')
    hours = tuple(samples[t] for t in range(sample.timestamp, sample.timestamp + 25 * 3600, 3600)
                  if t in samples)
    return PathMUF(sample.muf, sample.timestamp, hours)


def fetch_path_muf(home, remote):
    home, remote = globus.tidy_locator(home), globus.tidy_locator(remote)
    if not home or not remote:
        raise ValueError('Both stations need a Maidenhead locator')
    url = BASE + '/api/ptp.json?' + urlencode({'from_grid': home, 'to_grid': remote, 'path': 'short'})
    request = Request(url, headers={'User-Agent': f'ragtime-prop/{VERSION}', 'Accept': 'application/json'})
    with urlopen(request, timeout=30) as response:
        if not response.geturl().startswith(BASE + '/'):
            raise ValueError('Prediction redirected to an unexpected host')
        data = response.read(MAX_JSON + 1)
    if len(data) > MAX_JSON:
        raise ValueError('Path prediction is too large')
    return parse_prediction(json.loads(data), time.time())


def centre(locator):
    text = globus.tidy_locator(locator)
    lon = (ord(text[0]) - 65) * 20 - 180 + int(text[2]) * 2
    lat = (ord(text[1]) - 65) * 10 - 90 + int(text[3])
    if len(text) == 6:
        lon += (ord(text[4]) - 97 + 0.5) / 12
        lat += (ord(text[5]) - 97 + 0.5) / 24
    else:
        lon += 1
        lat += 0.5
    return lat, lon


def midpoint(a, b):
    def vector(place):
        lat, lon = map(math.radians, centre(place))
        return math.cos(lat)*math.cos(lon), math.cos(lat)*math.sin(lon), math.sin(lat)
    av, bv = vector(a), vector(b)
    x, y, z = (u + v for u, v in zip(av, bv))
    if math.sqrt(x*x + y*y + z*z) < 1e-10:
        # Antipodes have no unique short path: use a deterministic midpoint.
        x, y, z = -av[1], av[0], 0
    return math.degrees(math.atan2(z, math.hypot(x, y))), math.degrees(math.atan2(y, x))


class PathOverlay:
    def __init__(self, plugin, launch, fetch=fetch_path_muf, clock=time.time,
                 profile_fetch=None, changed=None):
        from .profile import fetch_profile
        self.plugin, self.launch, self.fetch, self.clock = plugin, launch, fetch, clock
        self.profile_fetch = profile_fetch or fetch_profile
        self.changed = changed or (lambda lines: None)
        self.profile = self.result = None
        self.profile_error = self.path_error = ''
        self.profile_pending = False
        self.profile_cache = {}
        self.call = self.remote = ''
        self.key = None
        self.generation = 0
        self.pending = False
        self.cache = {}
        plugin.on_ready(self.ready)
        plugin.on_station(lambda *_: self.refresh(force=True))
        plugin.on_globus_click(self.clicked)
        plugin.on_globus_menu(self.menu)

    def ready(self):
        if self.plugin.has_globus:
            self.plugin.globus_listen()
            self.plugin.set_globus_menu([
                menu_item('prop-path-select', 'Show path MUF here'),
                menu_item('prop-path-clear', 'Clear MUF path')])
            self.plugin.after(INTERVAL, self.tick)
        else:
            self.plugin.after(INTERVAL, self.tick)

    def clicked(self, click):
        if click.shift:
            self.selected('', '')
        elif click.station or not click.mark:
            # Ragtime already hit-tests the nearest native station dot.
            # Its station hit must win even when our path/point overlaps it.
            self.select_point(click)

    def select_point(self, click):
        locator = globus.tidy_locator(click.locator)
        if locator or click.station:
            self.selected(click.station or locator, locator)

    def menu(self, item, click):
        if item == 'prop-path-select':
            self.select_point(click)
        elif item == 'prop-path-clear':
            self.selected('', '')

    def selected(self, call, locator):
        self.call, self.remote = call, globus.tidy_locator(locator)
        self.refresh(force=True)

    def refresh(self, force=False, bypass_cache=False):
        home = globus.tidy_locator(self.plugin.locator)
        key = (home, self.call, self.remote)
        if key == self.key and self.pending:
            return
        changed = key != self.key
        if not changed and not force:
            return
        self.key = key
        self.generation += 1
        generation = self.generation
        self.pending = False
        self.profile = self.result = None
        self.profile_error = self.path_error = ''
        self.profile_pending = False
        if not self.call or not home or not self.remote:
            if self.plugin.has_globus:
                self.plugin.globus_remove(LAYER)
            self.changed(['Enter a grid or select a point on the map or Globus.'] if not self.call else
                         ['Path MUF unavailable: configure a valid home and destination locator.'])
            if self.call:
                self.plugin.log('Path MUF needs a locator for both your station and ' + self.call)
            return
        cached = None if bypass_cache else self.cache.get((home, self.remote))
        if not (cached and self.clock() - cached[0] < INTERVAL and abs(cached[1].timestamp - self.clock()) <= 3600):
            cached = None
        profile_cached = self.profile_cache.get((home, self.remote))
        if (profile_cached and self.clock() - profile_cached[0] < INTERVAL and
                all(s.timestamp is not None and abs(s.timestamp - self.clock()) <= 3600
                    for s in profile_cached[1].segments)):
            self.profile = profile_cached[1]
        if cached and self.profile is not None:
            self.draw(cached[1])
            return
        self.profile_pending = self.profile is None
        self.draw(cached[1] if cached else None)
        self.pending = True
        # Capture this selection: a later click may change self.remote before
        # the worker starts, but its result still belongs to this key.
        remote = self.remote
        profile_cached_valid = self.profile is not None
        def work():
            if not cached:
                try:
                    result, error = self.fetch(home, remote), None
                except Exception as exc:
                    result, error = None, str(exc) or type(exc).__name__
                self.plugin.call_soon(self.finished, generation, key, result, error)
            if profile_cached_valid:
                return
            try:
                profile, error = self.profile_fetch(home, remote), None
            except Exception as exc:
                profile, error = None, str(exc) or type(exc).__name__
            self.plugin.call_soon(self.profile_finished, generation, key, profile, error)
        self.launch(work)

    def cache_result(self, grids, result):
        self.cache[grids] = (self.clock(), result)
        while len(self.cache) > 32:
            del self.cache[next(iter(self.cache))]

    def finished(self, generation, key, result, error):
        if not self.plugin.running or generation != self.generation or key != self.key:
            return
        self.pending = self.profile_pending
        if error:
            self.draw(None, error)
            self.plugin.log('Path MUF: ' + error)
        else:
            self.cache_result((key[0], key[2]), result)
            self.draw(result)

    def profile_finished(self, generation, key, profile, error):
        if not self.plugin.running or generation != self.generation or key != self.key:
            return
        self.pending = self.profile_pending = False
        self.profile, self.profile_error = profile, error or ''
        if profile is not None and all(s.mhz is not None for s in profile.segments):
            self.profile_cache[(key[0], key[2])] = (self.clock(), profile)
            while len(self.profile_cache) > 32:
                del self.profile_cache[next(iter(self.profile_cache))]
        self.draw(self.result, self.path_error)

    def draw(self, result, error=None):
        self.result, self.path_error = result, error
        home, call, remote = self.key
        colour = '#5bc9ff' if result else '#8893a4'
        label = 'Path MUF %.1f MHz' % result.mhz if result else ('MUF unavailable' if error else 'MUF loading…')
        when = datetime.fromtimestamp(result.timestamp, timezone.utc).strftime('%d %b %H:%M UTC') if result else ''
        tip = (label + ' · KC2G short-path · ' + when) if result else (label + ' · ' + (error or 'Fetching KC2G prediction'))
        tip = ''.join(c if c.isprintable() else ' ' for c in tip)[:80]
        marks = [globus.path(home, remote, id='route', colour=colour, width=3, dash=not bool(result), tip=tip[:80]),
                 globus.point(home, id='home', label=(self.plugin.call or 'Home')[:32], size=4, colour=colour),
                 globus.point(remote, id='station', label=call[:32], size=5, colour=colour),
                 globus.point(midpoint(home, remote), id='muf', label=label, size=3, colour=colour, tip=tip[:80])]
        lines = [('%s → %s · ' % (self.plugin.call or home, call)) + label +
                 (' · ' + when if when else '')]
        segments = self.profile.segments if self.profile else ()
        if segments:
            # A segment is centered at the path midpoint too; keep the whole
            # path value in the readable summary instead of overlapping it.
            marks = [m for m in marks if m.get('id') != 'muf']
        available = [s for s in segments if s.mhz is not None]
        lowest = min(available, key=lambda s: s.mhz) if available else None
        for index, segment in enumerate(segments, 1):
            is_low = segment is lowest
            value = '%.1f MHz' % segment.mhz if segment.mhz is not None else 'unavailable'
            name = 'S%d %s%s' % (index, value, ' · LOW' if is_low else '')
            sample_time = datetime.fromtimestamp(segment.timestamp, timezone.utc).strftime('%H:%M UTC') if segment.timestamp is not None else ''
            marks.append(globus.point(segment.at, id='segment-%d' % index, label=name,
                                     size=7 if is_low else 4,
                                     colour='#ffb347' if is_low else '#5bc9ff',
                                     tip=('S%d: MUF %s%s · ~3000 km segment' %
                                          (index, value, ' · LOW' if is_low else '')) +
                                         (' · ' + sample_time if sample_time else '')))
        if segments:
            lines.append('Segment MUFs (~3000 km each): ' + ' · '.join(
                'S%d %s' % (i, ('%.1f' % s.mhz if s.mhz is not None else '—'))
                for i, s in enumerate(segments, 1)) + ' MHz')
            lines.append(('Lowest sampled segment: %.1f MHz' % lowest.mhz if lowest else 'Segment MUFs unavailable') +
                         (' · Partial data' if len(available) != len(segments) else '') +
                         ' · Reference segments are not actual modeled hops.')
        elif self.profile_pending:
            lines.append('Loading reference-segment MUFs…')
        elif self.profile_error:
            lines.append('Segment MUFs unavailable. Select the point again to retry.')
        else:
            lines.append('Paths up to 3000 km use the whole-path prediction only.')
        self.changed(lines)
        if self.plugin.has_globus:
            self.plugin.globus_layer(LAYER, 'Path MUF · KC2G', marks)

    def tick(self):
        self.refresh(force=True)
        self.plugin.after(INTERVAL, self.tick)
