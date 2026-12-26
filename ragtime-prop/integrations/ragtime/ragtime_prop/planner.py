"""Plugin-only planning views, using the existing Ragtime event thread."""

import base64
import time

from ragtime_plugin import globus, ui

from . import feeds, forecast, next_maps
from .kc2g import RANGES, display, reliability
from .planning import Records, greyline, stamp, transition, trend

PAGES = {'signals': 'Signals', 'planner': 'Band planner', 'spots': 'Reports', 'history': 'History', 'solar': 'Solar'}
TAB = 'propagation'


class Planner:
    def __init__(self, tab):
        self.tab = tab
        self.plugin = tab.plugin
        self.records = Records(self.plugin.data_dir)
        self.plugin.on_shutdown(self.records.close)
        self.local = False
        self.threshold = 50
        self.power = 100
        self.layer = None
        self.busy = set()
        self.queue = []
        self.active = 0
        self.errors = {}
        self.cache = {}
        self.attempts = {}
        self.hits = []
        self.page = 0

    @property
    def home(self):
        return globus.tidy_locator(self.plugin.locator)

    @property
    def bands(self):
        return forecast.BANDS

    @property
    def freq(self):
        return self.bands[self.tab.band]

    @property
    def zone(self):
        return 'Local' if self.local else 'UTC'

    def band_menu(self):
        return ui.menu(
            'band',
            self.tab.band,
            [ui.item(b, b, checked=b == self.tab.band) for b in self.bands]
            + [ui.separator(), ui.item('frequency', 'Find band by MHz…')],
        )

    def menu(self):
        o = self.plugin.path_overlay
        return [
            ui.item('save', 'Save selected path', enabled=bool(o.remote)),
            ui.item('add', 'Add favorite…'),
            ui.item('grey', 'Greyline', enabled=bool(o.remote and self.home)),
            ui.item('power', f'Model power · {self.power:g} W…'),
            ui.item('threshold', f'BCR threshold · {self.threshold}%…'),
            ui.item('local', 'Local time', checked=self.local),
            ui.separator(),
            *[ui.item(k, v) for k, v in PAGES.items()],
        ]

    def toolbar(self, views):
        page = self.tab.kind
        items = [views, ui.menu('tools', PAGES[page], self.menu())]
        if page == 'signals':
            return items + self.tab.signals.controls()
        if page == 'planner':
            items.extend(
                [
                    self.band_menu(),
                    ui.button('reload', 'Refresh'),
                    ui.menu(
                        'remove',
                        'Remove',
                        [ui.item(str(i), name) for i, name in enumerate(self.records.favorites)]
                        or [ui.item('none', 'No favorites', enabled=False)],
                    ),
                ]
            )
        elif page == 'history':
            items.extend(
                [
                    self.band_menu(),
                    ui.check('record', 'Record', self.records.enabled),
                    ui.button('erase', 'Clear…'),
                ]
            )
        else:
            items.append(ui.button('reload', 'Refresh'))
        if page in ('history', 'planner'):
            items.extend([ui.button('prev', '‹', enabled=self.page > 0), ui.button('next', '›')])
        return items

    def save(self, name, grid):
        grid = globus.tidy_locator(grid)
        name = ''.join(c for c in name.upper().strip() if c.isprintable())[:18] or grid
        if not grid:
            self.plugin.tell('Enter a valid 4- or 6-character grid.', tab=TAB)
            return
        if name not in self.records.favorites and len(self.records.favorites) >= 20:
            self.plugin.tell('Remove a favorite first. The planner holds 20 destinations.', tab=TAB)
            return
        self.records.save(name, grid)
        self.tab.switch('planner')

    def control(self, control, value):
        o = self.plugin.path_overlay
        if control in ('tools', 'forecast-tools'):
            if value in PAGES:
                if value == 'signals':
                    self.tab.signals.focus = None
                self.tab.switch(value)
            elif value == 'power':

                def set_power(answer):
                    if not answer:
                        return
                    try:
                        power = float(answer['watts'])
                    except ValueError:
                        power = 0
                    if not 0.01 <= power <= 1500:
                        self.plugin.tell('Enter 0.01 to 1500 watts.', tab=TAB)
                        return
                    if power != self.power:
                        self.power = power
                        self.tab.was_open = None
                        o.change_power(power)
                        if self.tab.kind in next_maps.LOCAL:
                            self.tab.refresh()
                        if self.tab.kind == 'planner':
                            self.load()
                        self.tab.update()

                self.plugin.ask(
                    'Model transmit power',
                    [ui.text_field('watts', 'Watts', value=f'{self.power:g}', max=10)],
                    text='Forecast only. Your radio settings stay unchanged.',
                    tab=TAB,
                    on_answer=set_power,
                )
            elif value == 'threshold':

                def set_threshold(answer):
                    if not answer:
                        return
                    raw = answer['percent'].strip()
                    if not raw.isascii() or not raw.isdigit() or not 0 <= int(raw) <= 99:
                        self.plugin.tell('Enter a whole percentage from 0 to 99.', tab=TAB)
                        return
                    self.threshold = int(raw)
                    self.tab.was_open = None
                    self.tab.check_alert()
                    self.tab.update()

                self.plugin.ask(
                    'Basic circuit reliability',
                    [ui.text_field('percent', 'Above (%)', value=str(self.threshold), max=2)],
                    text='Applies to the lowest qualifying band, windows and alerts.',
                    tab=TAB,
                    on_answer=set_threshold,
                )
            elif value == 'local':
                self.local = not self.local
            elif value == 'grey' and self.home and o.remote:
                self.plugin.tell(
                    greyline(self.home, o.remote, o.clock(), self.local),
                    title='Greyline · Next 24 h · ' + self.zone,
                    tab=TAB,
                )
            elif value == 'save' and o.remote:
                self.save(o.call, o.remote)
            elif value == 'add':
                self.plugin.ask(
                    'Add favorite',
                    [
                        ui.text_field('name', 'Call or name', max=18),
                        ui.text_field('grid', 'Grid', max=6),
                    ],
                    tab=TAB,
                    on_answer=lambda v: self.save(v['name'], v['grid']) if v else None,
                )
            else:
                return False
        elif control == 'band' and value == 'frequency':

            def set_frequency(v):
                if not v:
                    return
                try:
                    number = float(v['mhz'])
                except ValueError:
                    number = 0
                for band, (low, high) in zip(self.bands, RANGES, strict=True):
                    if low <= number <= high:
                        self.tab.select_band(band)
                        return
                self.plugin.tell('No KC2G planner band covers that frequency.', tab=TAB)

            self.plugin.ask(
                'Find band · uses KC2G’s band frequency',
                [ui.text_field('mhz', 'MHz', value=str(self.freq), max=12)],
                tab=TAB,
                on_answer=set_frequency,
            )
        elif control == 'hour':
            self.tab.selected_hour = min(24, max(0, int(value)))
        elif control == 'remove' and value.isdigit() and int(value) < len(self.records.favorites):
            self.records.remove(list(self.records.favorites)[int(value)])
        elif control == 'record':
            if self.records.enabled != bool(value):
                self.records.toggle()
        elif control == 'erase':

            def erase(answer):
                if answer is not None:
                    self.records.write('DELETE FROM history')
                    self.records.write('DELETE FROM circuits')
                    self.records.last.clear()
                    self.tab.update()

            self.plugin.ask('Delete all recorded path history?', ok='Delete', tab=TAB, on_answer=erase)
        elif control in ('prev', 'next'):
            self.page = max(0, self.page + (1 if control == 'next' else -1))
        elif control == 'reload':
            self.load(True)
        elif control == 'layers' and value in ('aurora', 'drap'):
            self.layer = value if self.layer != value else None
            self.load()
        else:
            return False
        self.tab.update()
        return True

    def request(self, key, fetch, ttl, force=False, cooldown=0):
        now = time.time()
        if key in self.busy or (not force and key in self.cache and now - self.cache[key][0] < ttl):
            return
        group = key[0] if isinstance(key, tuple) else key
        if now - self.attempts.get(group, 0) < cooldown:
            if key not in self.cache and key not in self.errors:
                self.errors[key] = 'Refresh after the five-minute request interval'
            return
        self.attempts[group] = now
        self.busy.add(key)
        self.errors.pop(key, None)

        def work():
            try:
                result = fetch()
            except Exception as e:
                self.plugin.call_soon(done, None, str(e)[:70] or 'Unavailable')
            else:
                self.plugin.call_soon(done, result, None)

        def done(result, error):
            if not self.plugin.running:
                return
            if key in ('aurora', 'drap') and not error:
                self.plugin.request(
                    'tab.image',
                    {'image': 'prop-' + key, 'png': base64.b64encode(result[0]).decode()},
                    on_result=lambda _: finish(result[1], None),
                    on_error=lambda _: finish(None, 'Layer upload failed'),
                )
            else:
                finish(result, error)

        def finish(result, error):
            self.busy.discard(key)
            self.active -= 1
            if not self.plugin.running:
                return
            self.dispatch()
            if error:
                self.errors[key] = error
                self.cache.pop(key, None)
            else:
                self.cache[key] = time.time(), result
                if isinstance(key, tuple) and key[0] == 'path' and key[3] == self.power:
                    self.plugin.path_overlay.cache_result((key[1], key[2]), result)
                    self.records.remember(key[1], key[2], result, self.power)
            for store in (self.cache, self.errors):
                while len(store) > 80:
                    del store[next(iter(store))]
            self.tab.update()

        self.queue.append(work)
        self.dispatch()

    def dispatch(self):
        while self.active < 3 and self.queue:
            self.active += 1
            self.tab.launch(self.queue.pop(0))

    def load(self, force=False):
        page, home = self.tab.kind, self.home
        if page == 'planner' and home:
            o = self.plugin.path_overlay
            for grid in set(self.records.favorites.values()):
                key = ('path', home, grid, self.power)
                cached = o.cache.get((home, grid))
                if cached and not force and o.clock() - cached[0] < 900:
                    self.cache[key] = time.time() - (o.clock() - cached[0]), cached[1]
                self.request(key, lambda g=grid, fetch=o.fetch: fetch(home, g), 900, force)
        elif page == 'spots' and home:
            for name in ('WSPR', 'PSK'):
                self.request((name, home[:4]), lambda n=name: feeds.spots(n, home), 300, force, 300)
        elif page == 'solar':
            self.request('solar', feeds.solar, 900, force, 60)
        elif page not in PAGES and page != 'forecast' and self.layer:
            layer = self.layer
            self.request(layer, lambda: feeds.layer(layer), 900, force, 60)

    def image(self):
        if self.layer and self.layer in self.cache and time.time() - self.cache[self.layer][0] < 1800:
            return 'prop-' + self.layer

    def status(self):
        if self.tab.kind == 'signals':
            live = self.tab.signals
            if not live.allowed:
                return 'Live data off · Recent Work remains available on maps'
            return live.warning or 'Last 24h · Observed SNR · Select a station to compare with KC2G'
        if self.records.warning:
            return self.records.warning
        if self.tab.kind not in PAGES and self.tab.kind != 'forecast' and self.layer:
            chart = self.tab.charts.get(self.tab.kind)
            if chart and chart.map_bounds is None:
                return 'NOAA overlay unavailable · Chart has no geographic bounds'
            if self.layer in self.errors:
                return self.errors[self.layer]
            if self.image():
                return 'NOAA · ' + self.cache[self.layer][1]
            return 'Loading NOAA layer…' if self.layer in self.busy else 'NOAA layer expired · Refresh'
        return {
            'planner': 'KC2G · Select a row to open its forecast · Times approximate',
            'spots': 'Last hour · Home grid / matching path reports · Sampled counts',
            'history': 'KC2G · Recorded model samples · 30 days · ' + self.zone,
            'solar': 'NOAA SWPC · Observation times in UTC',
        }.get(self.tab.kind)

    def click(self, event):
        if event.what == 'down' and event.button == 'left':
            if self.tab.kind == 'signals':
                self.tab.signals.click(event)
                return
            for top, bottom, name, grid in self.hits:
                if top <= event.y < bottom and self.records.favorites.get(name) == grid:
                    self.plugin.path_overlay.selected(name, grid)
                    self.tab.switch('forecast')
                    break

    def paint(self, c):
        self.hits = []
        w, h = c.width, c.height
        c.pen(None)
        c.brush('#101e31')
        c.rect(0, 0, w, h)

        def label(x, y, text, colour='#edf4ff', size=12, bold=False):
            c.font(size, bold=bold)
            c.text_colour(colour)
            c.text(x, y, str(text), 'w')

        def row(y, fields, xs, heading=False):
            c.brush('#203550' if heading else '#162a42')
            c.rect(8, y - 12, w - 16, 24, 3)
            for x, value in zip(xs, fields, strict=False):
                colour = {'inside': '#44cd9b', 'edge': '#ffc469', 'outside': '#aec3df'}.get(
                    value, '#edf4ff'
                )
                label(
                    12 + x * (w - 24),
                    y,
                    value,
                    '#9fbedf' if heading else colour,
                    11 if w < 510 else 12,
                    heading,
                )

        def message(key):
            return 'Loading…' if key in self.busy else self.errors.get(key, 'Unavailable')

        o, page = self.plugin.path_overlay, self.tab.kind
        now = o.clock()
        if w < 360 or h < {'spots': 390, 'solar': 255}.get(page, 180):
            label(12, 24, 'Enlarge the panel for this view.')
            return
        label(12, 22, PAGES[page], size=17, bold=True)
        if page == 'signals':
            self.tab.signals.paint(c,label,row)
            return
        if page == 'solar':
            if 'solar' not in self.cache:
                label(12, 56, message('solar'))
                return
            xs = [0, 0.4, 0.61]
            row(58, ['Index', 'Value', 'UTC'], xs, True)
            for i, entry in enumerate(self.cache['solar'][1]):
                row(86 + i * 28, entry, xs)
            label(12, 236, 'Missing indices are omitted. Refresh for new data.', '#a8c6e8')
            return
        if not self.home:
            label(12, 56, 'Set a home locator in Ragtime.')
            return
        if page == 'spots':
            label(130, 22, self.home[:4] + ' ↔ ' + (o.remote[:4] or 'select a path'))
            xs = [0, 0.18, 0.48, 0.74]
            row(58, ['Band', 'BCR', 'WSPR', 'PSK'], xs, True)
            sources = []
            for i, key in enumerate([('WSPR', self.home[:4]), ('PSK', self.home[:4])]):
                cached = self.cache.get(key)
                if cached and time.time() - cached[0] > 3600:
                    cached = None
                    self.errors[key] = 'Expired · Refresh'
                sources.append(feeds.counts(cached[1], o.remote, now) if cached else {})
                line = stamp(cached[0], self.local) + ' ' + self.zone if cached else message(key)
                label(12, h - 40 + i * 19, key[0] + ' · ' + line, '#abc9e8', 11)
            sample = (
                o.result.forecast[0]
                if o.result and o.result.forecast and abs(o.result.timestamp - now) <= 3600
                else None
            )
            for i, (name, freq) in enumerate(forecast.BANDS.items()):
                values = [' / '.join(map(str, s[name])) if s else '—' for s in sources]
                row(
                    84 + i * 26,
                    [name, display(reliability([sample], freq)) if sample else '—', *values],
                    xs,
                )
            return
        spacing = 30 if page == 'history' else 49
        per = max(1, int((h - 90) // spacing))
        if page == 'history':
            if not o.remote:
                label(12, 58, 'Select a path to compare past days.')
                return
            label(128, 22, f'{self.home} → {o.remote} · {self.power:g} W')
            entries = self.records.history(self.home, o.remote, now, self.freq, self.power)
            xs = [0, 0.41, 0.63, 0.81]
            row(58, ['Sample', 'BCR', 'MUF prob.', 'Δ 24 h'], xs, True)
            previous = {ts // 3600: bcr for ts, bcr, _ in entries}
        else:
            label(
                150,
                22,
                f'{self.tab.band} · {self.freq:.6f}'.rstrip('0').rstrip('.')
                + f' MHz · {self.power:g} W',
            )
            entries = list(self.records.favorites.items())
            xs = [0, 0.22, 0.40, 0.62, 0.85] if w >= 490 else [0, 0.25, 0.48, 0.71]
            row(
                58,
                ['Station', 'BCR', 'Δ pp/h', 'Next', 'Span']
                if w >= 490
                else ['Station', 'BCR', 'Δ pp/h', 'Next'],
                xs,
                True,
            )
        if not entries:
            label(
                12,
                92,
                'No samples for this path yet.'
                if page == 'history'
                else 'Use Band planner → Add favorite…',
            )
            return
        self.page = min(self.page, (len(entries) - 1) // per)
        for i, entry in enumerate(entries[self.page * per : (self.page + 1) * per]):
            y = 88 + i * spacing
            if page == 'history':
                ts, bcr, pop = entry
                old = previous.get(ts // 3600 - 24)
                row(
                    y,
                    [
                        stamp(ts, self.local),
                        display(bcr),
                        display(pop),
                        f'{bcr - old:+.1f} pp' if old is not None else '—',
                    ],
                    xs,
                )
                continue
            name, grid = entry
            self.hits.append((y - 13, y + 31, name, grid))
            key = ('path', self.home, grid, self.power)
            result = self.cache.get(key, (0, None))[1]
            if not result or not result.forecast or abs(result.timestamp - now) > 3600:
                row(y, [name[:10], message(key)[:32] if not result else 'Stale'], xs)
                continue
            hours = result.forecast
            event, span = transition(hours, self.freq, now, self.threshold)
            if w < 490:
                event = event.replace('Opens ', '↑').replace('Closes ', '↓')
            row(
                y,
                [
                    name[:10],
                    display(reliability(hours, self.freq)),
                    trend(hours, 0, self.freq),
                    event,
                    span,
                ],
                xs,
            )
            lookup = {hour.timestamp: hour for hour in hours}
            step = (w - 24) / 25
            for index in range(25):
                sample = lookup.get(result.timestamp + index * 3600)
                status = forecast.state(sample, self.freq, self.threshold)
                bcr = sample.cells[self.freq].bcr if status != 'unknown' else None
                c.brush(forecast.grid_colour(status, bcr))
                c.rect(12 + index * step, y + 15, step - 2, 12, 2)
                if status == 'unknown':
                    label(12 + index * step + step / 2 - 2, y + 21, '·')
        footer = f'Page {self.page + 1} of {(len(entries) + per - 1) // per}'
        if page == 'planner':
            footer += f'     Now → +24 h · BCR >{self.threshold}% · Green ≥90%'
        label(12, h - 13, footer, '#abc9e8', 11)
