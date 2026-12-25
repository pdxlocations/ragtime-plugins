"""Local Globus overlay using KC2G's short-path point-to-point prediction."""
from __future__ import annotations
from datetime import datetime, timezone
from functools import partial
import math
import time
from ragtime_plugin import globus, menu_item
from .kc2g import display, fetch_path, reliability

LAYER = 'prop-path-muf'
INTERVAL = 900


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
    def __init__(self, plugin, launch, fetch=None, clock=time.time,
                 profile_fetch=None, changed=None):
        self.plugin, self.launch, self.clock = plugin, launch, clock
        self.fetch = fetch or partial(fetch_path, power=100)
        self.profile_fetch = profile_fetch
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
                menu_item('prop-path-select', 'Show path forecast here'),
                menu_item('prop-path-clear', 'Clear forecast path')])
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
        if click.station:
            station = self.plugin.propagation.lookup(click.station)
            if station:
                locator = station['locator']
        if locator or click.station:
            self.selected(click.station or locator, locator)

    def menu(self, item, click):
        if item == 'prop-path-select':
            self.select_point(click)
        elif item == 'prop-path-clear':
            self.selected('', '')

    def change_power(self, watts):
        # Detach replies for the old station configuration, including segment workers.
        self.fetch = partial(fetch_path, power=watts)
        self.generation += 1
        self.pending = False
        self.cache.clear()
        self.profile_cache.clear()
        if self.remote:
            self.refresh(force=True)

    def selected(self, call, locator):
        if call and not globus.tidy_locator(locator):
            station = self.plugin.propagation.lookup(call)
            if station:
                locator = station['locator']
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
                         ['Path forecast unavailable: configure a valid home and destination locator.'])
            if self.call:
                self.plugin.log('Path forecast needs a locator for both your station and ' + self.call)
            return
        cached = None if bypass_cache else self.cache.get((home, self.remote))
        if not (cached and self.clock() - cached[0] < INTERVAL and abs(cached[1].timestamp - self.clock()) <= 3600):
            cached = None
        profile_cached = None if bypass_cache else self.profile_cache.get((home, self.remote))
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
        from .profile import fetch_profile
        fetch = self.fetch
        segments = self.profile_fetch or partial(fetch_profile,fetch=fetch)
        profile_cached_valid = self.profile is not None
        def work():
            if not cached:
                try:
                    result, error = fetch(home, remote), None
                except Exception as exc:
                    result, error = None, str(exc) or type(exc).__name__
                self.plugin.call_soon(self.finished, generation, key, result, error)
            if profile_cached_valid:
                return
            try:
                profile, error = segments(home, remote), None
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
            self.plugin.log('Path forecast: ' + error)
        else:
            self.cache_result((key[0], key[2]), result)
            self.draw(result)

    def profile_finished(self, generation, key, profile, error):
        if not self.plugin.running or generation != self.generation or key != self.key:
            return
        self.pending = self.profile_pending = False
        self.profile, self.profile_error = profile, error or ''
        if profile is not None and all(s.forecast for s in profile.segments):
            self.profile_cache[(key[0], key[2])] = (self.clock(), profile)
            while len(self.profile_cache) > 32:
                del self.profile_cache[next(iter(self.profile_cache))]
        self.draw(self.result, self.path_error)

    def path_label(self):
        tab = self.plugin.propagation
        if not self.result:
            return 'BCR unavailable' if self.path_error else 'BCR loading…'
        value = reliability(self.result.forecast, tab.planner.freq)
        label = f'{tab.band} BCR {display(value)}'
        sample = self.result.forecast[0]
        if 'opmuf' in sample.muf:
            label += f' · OPMUF {sample.mhz()} MHz'
        return label

    def segment_values(self):
        segments = self.profile.segments if self.profile else ()
        ts = self.result.timestamp if self.result else None
        values = [reliability(s.forecast, self.plugin.propagation.planner.freq, ts) for s in segments]
        low = min(((v,i) for i,v in enumerate(values) if v is not None), default=(None,None))[1]
        return values, low

    def draw(self, result, error=None):
        self.result, self.path_error = result, error
        home, call, remote = self.key
        colour = '#5bc9ff' if result else '#8893a4'
        label = self.path_label()
        when = datetime.fromtimestamp(result.timestamp, timezone.utc).strftime('%d %b %H:%M UTC') if result else ''
        tip = (label + ' · KC2G short-path · ' + when) if result else (label + ' · ' + (error or 'Fetching KC2G prediction'))
        tip = ''.join(c if c.isprintable() else ' ' for c in tip)[:80]
        # Globus has no screen offsets or collision handling. Give the whole
        # route one label, reusing the central sample dot on odd-length profiles.
        sample = result.forecast[0] if result else None
        caption = f'OPMUF {sample.mhz()} MHz' if sample and 'opmuf' in sample.muf else label
        destination = remote if call == remote else f'{call} · {remote}'
        marks = [globus.path(home, remote, id='route', colour=colour, width=2, dash=not bool(result), tip=tip),
                 globus.point(home, id='home', size=4, colour=colour,
                              tip=f'{self.plugin.call or "Home"} · {home}'[:80]),
                 globus.point(remote, id='station', size=5, colour=colour,
                              tip=f'{destination} · {label}'[:80])]
        lines = [('%s → %s · ' % (self.plugin.call or home, call)) + label +
                 (' · ' + when if when else '') + f' · {self.plugin.propagation.planner.power} W SSB']
        segments = self.profile.segments if self.profile else ()
        middle = len(segments) // 2 if len(segments) % 2 else None
        if middle is None:
            marks.append(globus.point(midpoint(home, remote), id='muf', label=caption,
                                      size=3, colour=colour, tip=tip))
        values, low = self.segment_values()
        for i, segment in enumerate(segments):
            value = display(values[i]) if values[i] is not None else 'unavailable'
            detail = f'S{i+1}: BCR {value}' + (' · LOW' if i == low else '')
            ts = result.timestamp if result else segment.timestamp
            hour = next((h for h in segment.forecast if h.timestamp == ts), None)
            if hour and 'opmuf' in hour.muf:
                detail += f' · Segment OPMUF {hour.mhz()} MHz'
            if hour:
                detail += datetime.fromtimestamp(hour.timestamp, timezone.utc).strftime(' · %H:%M UTC')
            marks.append(globus.point(segment.at, id=f'segment-{i+1}',
                                     label=caption if i == middle else None,
                                     size=6 if i == low else 4,
                                     colour='#ffb347' if i == low else '#5bc9ff',
                                     tip=detail[:80]))
        if segments:
            lines.append('Segment BCR (~3000 km each): ' + ' · '.join(
                f'S{i+1} {display(v)}' for i,v in enumerate(values)))
            lines.append(('Lowest sampled segment: '+display(values[low]) if low is not None else 'Segment BCR unavailable') +
                         (' · Partial data' if None in values else '') +
                         ' · Reference segments are not actual modeled hops.')
        elif self.profile_pending:
            lines.append('Loading reference-segment BCR…')
        elif self.profile_error:
            lines.append('Segment BCR unavailable. Select the point again to retry.')
        else:
            lines.append('Paths up to 3000 km use the whole-path prediction only.')
        self.changed(lines)
        if self.plugin.has_globus:
            self.plugin.globus_layer(LAYER, 'Path forecast · KC2G', marks)

    def tick(self):
        self.refresh(force=True)
        self.plugin.after(INTERVAL, self.tick)
