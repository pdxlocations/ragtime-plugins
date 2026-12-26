"""Read-only station snapshots. Keep measured SNR separate from modeled reliability."""

from dataclasses import dataclass, asdict
import json
import math
from pathlib import Path
import re
from statistics import median
import time

from ragtime_plugin import globus, ui
from .kc2g import BANDS, RANGES, display, reliability
from .profile import route_geometry

DAY = 86400
MAX_ROWS = 5000
OPTIONS = {
    'follow': 'Follow radio band',
    'session': 'Follow session path',
    'colour': 'Color markers by SNR',
    'record': 'Save 24h locally',
    'alerts': 'Reception alerts',
}


def number(n):
    return n if type(n) in (int, float) and math.isfinite(n) else None


def band_of(item):
    hz = number(item.get('dial_hz'))
    if hz:
        for band, (low, high) in zip(BANDS, RANGES):
            if low <= hz / 1e6 <= high:
                return band
    return (item.get('band') or '').replace(' ', '') or '—'


def db(n):
    return '—' if n is None else f'{n:+.1f}'


def colour(n):
    if n is None:
        return '#a8b7ca'
    return '#48df91' if n >= 0 else '#ffd166' if n >= -10 else '#ff806b'


@dataclass(frozen=True)
class Sample:
    call: str
    band: str
    heard: int
    snr: float | None
    grid: str
    hz: int | None

    @property
    def key(self):
        return self.call, self.band, self.heard


def trend(samples):
    if not samples or samples[-1].snr is None:
        return '—'
    last = samples[-1]
    for first in samples:
        if first.snr is not None and 0 < last.heard - first.heard <= 1800:
            delta = last.snr - first.snr
            return ('↑' if delta >= 2 else '↓' if delta <= -2 else '→') + ' ' + db(delta)
    return '—'


class Signals:
    def __init__(self, tab):
        self.tab = tab
        self.plugin = tab.plugin
        self.path = Path(self.plugin.data_dir) / 'signals.json' if self.plugin.data_dir else None
        self.options = set()
        self.rows = {}
        self.latest = {}
        self.groups = {}
        self.hits = []
        self.bands = False
        self.focus = None
        self.generation = 0
        self.timer = None
        self.allowed = False
        self.warning = ''
        self.reset()
        self.plugin.on_limits(lambda *_: self.permission())

    def reset(self):
        self.rig = {}
        self.gear = {}
        self.peer = self.followed = ''
        self.baseline = False
        self.last_alert = 0

    def permission(self):
        allowed = self.plugin.desk_read and self.tab.opened
        if allowed == self.allowed:
            return
        self.allowed = allowed
        self.generation += 1
        if self.timer:
            self.timer.cancel()
        self.reset()
        self.warning = ''
        if allowed:
            self.restore()
            self.poll()
        else:
            self.options.clear()
            self.rows.clear()
            self.reindex()
            self.hits = []
            self.focus = None
        self.tab.update()

    def restore(self):
        if not self.path or not self.path.exists():
            return
        try:
            if self.path.stat().st_size > 2_000_000:
                raise ValueError()
            entries = json.loads(self.path.read_text(encoding='utf-8'))
            now = time.time()
            if not isinstance(entries, list):
                raise ValueError()
            restored = {}
            for entry in entries[-MAX_ROWS:]:
                s = Sample(**entry)
                if (
                    isinstance(s.call, str)
                    and re.fullmatch(r'[A-Z0-9./-]{1,32}', s.call)
                    and isinstance(s.band, str)
                    and len(s.band) <= 16
                    and type(s.heard) is int
                    and (not s.grid or globus.tidy_locator(s.grid))
                    and isinstance(s.grid, str)
                    and (s.snr is None or number(s.snr) is not None)
                    and (s.hz is None or number(s.hz) is not None)
                    and 0 <= now - s.heard <= DAY
                ):
                    restored[s.key] = s
            self.rows = restored
            self.options.add('record')
            self.reindex()
            self.save()
        except (OSError, ValueError, TypeError, RecursionError):
            self.warning = 'Cannot load signal history'

    def save(self):
        if not self.path:
            return
        try:
            if 'record' in self.options:
                tmp = self.path.with_suffix('.tmp')
                tmp.write_text(json.dumps([asdict(s) for s in self.rows.values()]), encoding='utf-8')
                tmp.replace(self.path)
            else:
                self.path.unlink(missing_ok=True)
            self.warning = ''
        except OSError:
            self.warning = 'Cannot update local signal history'

    def poll(self):
        generation = self.generation

        def done(data):
            if generation != self.generation:
                return
            self.timer = self.plugin.after(10, self.poll)
            if data is None:
                self.reset()
                self.warning = 'Station data unavailable · retrying'
                self.tab.update()
                return
            if self.warning.startswith('Station data'):
                self.warning = ''
                self.tab.update()
            self.consume(data, time.time())

        self.plugin.get_state(['stations', 'rig', 'gear', 'ragchew'], done, lambda _: done(None))

    def reindex(self):
        self.groups = {}
        self.latest = {}
        self.locations = {}
        for sample in sorted(self.rows.values(), key=lambda s: s.heard):
            self.groups.setdefault((sample.call, sample.band), []).append(sample)
            self.latest[sample.call] = sample
            if sample.grid:
                self.locations[sample.call] = sample

    def consume(self, data, now):
        previous = self.rig, self.gear, self.peer
        self.rig = data.get('rig') or {}
        self.gear = data.get('gear') or {}
        session = data.get('ragchew') or {}
        self.peer = (session.get('peer') or '').upper() if session.get('active') else ''
        before = self.rows
        rows = {k: s for k, s in before.items() if now - s.heard <= DAY}
        notices = []
        regions = {(s.band, s.grid[:2]) for s in rows.values() if s.grid and now - s.heard <= 3600}
        for item in data.get('stations') or []:
            call = (item.get('call') or '').upper()
            heard = number(item.get('heard_s'))
            if (
                not re.fullmatch(r'[A-Z0-9./-]{1,32}', call)
                or call == self.plugin.call.upper()
                or not heard
                or not -60 <= now - heard <= DAY
            ):
                continue
            grid = globus.tidy_locator(item.get('locator'))
            sample = Sample(
                call,
                band_of(item),
                int(heard),
                number(item.get('snr_db')),
                grid,
                number(item.get('dial_hz')),
            )
            rows[sample.key] = sample
            if (
                self.baseline
                and 'alerts' in self.options
                and sample.key not in before
                and now - heard <= 60
            ):
                prior = self.groups.get((call, sample.band), [])
                region = sample.band, grid[:2]
                if grid and region not in regions:
                    notices.append(f'{call} · {sample.band} · new field {grid[:2]} in the past hour')
                    regions.add(region)
                elif (
                    prior
                    and 0 < heard - prior[-1].heard <= 1800
                    and prior[-1].snr is not None
                    and sample.snr is not None
                ):
                    change = sample.snr - prior[-1].snr
                    if change >= 6:
                        notices.append(f'{call} · {sample.band} · improved {change:.1f} dB')
        self.baseline = True
        if len(rows) > MAX_ROWS:
            rows = {s.key: s for s in sorted(rows.values(), key=lambda s: s.heard)[-MAX_ROWS:]}
        if rows != before:
            self.rows = rows
            self.reindex()
            if 'record' in self.options:
                self.save()
        if notices and now - self.last_alert >= 300:
            self.last_alert = now
            self.plugin.tell('\n'.join(notices[:4]), title='Reception changes', tab='propagation')
        self.follow()
        if rows != before or previous != (self.rig, self.gear, self.peer):
            self.tab.update()

    def follow(self):
        band = band_of(self.rig)
        if (
            'follow' in self.options
            and self.rig.get('dial_hz')
            and band in BANDS
            and self.tab.band != band
        ):
            self.tab.select_band(band, automatic=True)
        if not self.peer:
            self.followed = ''
        if 'session' in self.options and self.peer and self.peer != self.followed:
            row = self.tab.lookup(self.peer)
            if row:
                self.followed = self.peer
                self.focus = None
                self.plugin.path_overlay.selected(self.peer, row['locator'])

    def merge(self, known):
        for call, s in self.latest.items():
            old = known.get(call, {})
            if (old.get('heard') or 0) > s.heard:
                continue
            location = self.locations.get(call)
            grid = old.get('locator')
            if location and old.get('source') != 'manual' and location.heard >= old.get('located', 0):
                grid = location.grid
            if grid:
                known[call] = dict(
                    call=call,
                    locator=grid,
                    seen=s.heard,
                    heard=s.heard,
                    source='live',
                    snr=s.snr,
                    band=s.band,
                )

    def controls(self):
        options = [
            ui.item(
                k,
                'Stop saving and delete file' if k == 'record' and k in self.options else label,
                checked=k in self.options,
                enabled=self.allowed and (k != 'record' or bool(self.path)),
            )
            for k, label in OPTIONS.items()
        ]
        return [
            ui.menu('signal-options', 'Options', options),
            ui.check('signal-bands', 'By band', self.bands),
            ui.button('prev', '‹', enabled=self.tab.planner.page > 0),
            ui.button('next', '›'),
        ]

    def control(self, key, value):
        if key == 'signal-bands':
            self.bands = bool(value)
            self.tab.planner.page = 0
        elif key == 'signal-options' and value in OPTIONS and self.allowed:
            self.options.symmetric_difference_update({value})
            if value == 'record':
                self.save()
            if value == 'session':
                self.followed = ''
            self.follow()
        else:
            return False
        self.tab.update()
        return True

    def summary(self):
        o = self.plugin.path_overlay
        s = self.latest.get(o.call)
        if not s or (s.grid and s.grid != o.remote):
            return ''
        samples = self.groups[s.call, s.band]
        return f'RX {s.call} · {s.band} · {db(s.snr)} dB · {max(0, int((time.time() - s.heard) / 60))} min ago · Δ30m {trend(samples)} dB'

    def click(self, event):
        for top, bottom, s in self.hits:
            if top <= event.y < bottom:
                self.focus = (s.call, s.band)
                if s.band in BANDS:
                    self.tab.select_band(s.band)
                row = self.tab.lookup(s.call)
                grid = s.grid or (row['locator'] if row else '')
                if grid and s.band in BANDS:
                    self.plugin.path_overlay.selected(s.call, grid)
                self.tab.update()
                break

    def activity(self):
        home = self.tab.planner.home
        by_band = {}
        for s in self.rows.values():
            by_band.setdefault(s.band, []).append(s)
        for band, samples in sorted(by_band.items()):
            values = [s.snr for s in samples if s.snr is not None]
            distances = [route_geometry(home, s.grid)[3] for s in samples if home and s.grid]
            yield [
                band,
                str(len({s.call for s in samples})),
                db(median(values)) if values else '—',
                f'{max(distances):,.0f}' if distances else '—',
            ]

    def paint(self, c, label, row):
        w, h = c.width, c.height
        self.hits = []
        if not self.allowed:
            label(12, 58, 'Settings → Plugins → Ragtime Prop')
            label(12, 82, 'Permissions → May read the station')
            label(12, 112, 'Requires a Ragtime build with state.get.', size=11)
            return
        hz = self.rig.get('dial_hz')
        rig = f'{hz / 1e6:.5f} MHz' if hz else 'Dial —'
        gear = self.gear

        def line(y, text, color='#c1d7ef'):
            label(12, y, text[: int((w - 24) / 7)], color, 12)

        peer = self.peer or '—'
        if self.peer and 'session' in self.options and self.peer != self.followed:
            peer += ' (grid needed)'
        line(50, f'{rig} · {band_of(self.rig)} · Session {peer} · Gear {gear.get("name") or "—"}')
        line(
            70,
            f'Auto path SNR {db(number(gear.get("path_snr_db")))} dB · {gear.get("snr_from") or "Source unknown"}',
        )
        if self.bands:
            items = list(self.activity())
            xs = [0, 0.22, 0.46, 0.75]
            row(100, ['Band', 'Stations', 'Median dB', 'Max km'], xs, True)
        else:
            items = sorted(
                (group[-1] for group in self.groups.values()), key=lambda s: s.heard, reverse=True
            )
            columns = ['Station', 'Band', 'RX dB', 'Δ30m dB', 'UTC']
            xs = [0, 0.23, 0.37, 0.55, 0.77]
            if w >= 680:
                columns += ['Grid', 'Dial MHz']
                xs = [0, 0.18, 0.28, 0.40, 0.55, 0.70, 0.83]
            row(100, columns, xs, True)
        if not items:
            line(134, 'Waiting for stations heard in the past 24 hours.')
            return
        graph = not self.bands and h >= 330
        size = max(1, int((h - (310 if graph else 125)) / 28))
        planner = self.tab.planner
        planner.page = min(planner.page, (len(items) - 1) // size)
        start = planner.page * size
        for i, item in enumerate(items[start : start + size]):
            y = 128 + i * 28
            if self.bands:
                row(y, item, xs)
            else:
                s = item
                group = self.groups[s.call, s.band]
                values = [
                    s.call,
                    s.band,
                    db(s.snr),
                    trend(group),
                    time.strftime('%H:%M:%S', time.gmtime(s.heard)),
                ]
                if w >= 680:
                    values += [s.grid or '—', f'{s.hz / 1e6:.5f}' if s.hz else '—']
                row(y, values, xs)
                if self.focus == (s.call, s.band):
                    c.brush('#65dcf3')
                    c.rect(8, y - 12, 3, 24)
                self.hits.append((y - 13, y + 13, s))
        if graph:
            o = self.plugin.path_overlay
            selected = self.latest.get(o.call)
            key = self.focus or (o.call, self.tab.band)
            if key not in self.groups and selected:
                key = (o.call, selected.band)
            samples = self.groups.get(key) or self.groups[items[start].call, items[start].band]
            s = samples[-1]
            line(
                h - 160,
                f'{s.call} · {s.band} · RX {db(s.snr)} dB · Δ30m {trend(samples)} dB',
                '#65dcf3',
            )
            if (
                o.result
                and o.result.forecast
                and o.call == s.call
                and s.band in BANDS
                and (not s.grid or o.remote == s.grid)
            ):
                bcr = reliability(o.result.forecast, BANDS[s.band])
                model_time = time.strftime('%H:%M', time.gmtime(o.result.timestamp))
                line(
                    h - 139,
                    f'KC2G {model_time} UTC · BCR {display(bcr)} · OPMUF {o.result.forecast[0].mhz()} MHz',
                    '#ffc469',
                )
            else:
                if s.band not in BANDS:
                    line(h - 139, 'No KC2G model for this band.')
                elif o.call == s.call and o.pending:
                    line(h - 139, 'Loading KC2G forecast…')
                elif o.call == s.call and o.path_error:
                    line(h - 139, 'KC2G forecast unavailable.')
                else:
                    line(h - 139, 'Select a located station for a KC2G comparison.')
            self.graph(c, label, samples)

    def graph(self, c, label, samples):
        w, h = c.width, c.height
        points = [s for s in samples if s.snr is not None]
        if not points:
            label(12, h - 85, 'No measured SNR for this station.')
            return
        now = time.time()
        low = min(-10, min(s.snr for s in points))
        high = max(5, max(s.snr for s in points))

        def y(n):
            return h - 38 - 78 * (n - low) / (high - low)

        for level in (low, 0, high):
            label(10, y(level), f'{level:+.0f}', '#91afca', 10)
            c.pen('#34516c', 1)
            c.line(46, y(level), w - 16, y(level))
        # Coalesce dense traces to one sample per horizontal pixel.
        left = max(now - DAY, min(points[0].heard, now - 1800))
        trace = {}
        for s in points:
            x = round(46 + (w - 62) * min(1, max(0, (s.heard - left) / (now - left))))
            trace[x] = s
        c.pen('#65dcf3', 2)
        c.brush('#65dcf3')
        prev = None
        for x, s in trace.items():
            if prev and s.heard - prev[1].heard <= 1800:
                c.line(prev[0], y(prev[1].snr), x, y(s.snr))
            c.circle(x, y(s.snr), 2)
            prev = (x, s)
        label(46, h - 15, time.strftime('%H:%M UTC', time.gmtime(left)), '#91afca', 10)
        label(w - 48, h - 15, 'Now', '#91afca', 10)
