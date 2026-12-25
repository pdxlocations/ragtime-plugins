"""Read-only DATA2G spot browser for Ragtime."""

import json
import os
from pathlib import Path
from urllib.error import HTTPError
import threading
import time

from ragtime_plugin import Plugin, globus, menu_item, ui
from view import paint, utc
from spots import BANDS, DAY, RETENTION, LIMIT, fetch, merge, read_cache, write_cache, heard_by
import live

META = json.loads(Path(__file__).with_name('plugin.json').read_text(encoding='utf-8'))
TAB = 'data2g-spots'
WINDOWS = {'15m': 900, '1h': 3600, '2h': 7200, '6h': 21600, '12h': 43200, '24h': DAY, '48h': RETENTION}
SCOPES = ('All spots', 'Heard me', 'I heard')
INTERVAL = 300
AUTO_INTERVAL = 900
DEFAULT_WINDOW = '12h'


def launch_thread(work):
    threading.Thread(target=work, name='psk-reporter', daemon=True).start()


class Browser:
    def __init__(
        self,
        plugin,
        download=fetch,
        launch=launch_thread,
        clock=time.time,
        timer=time.monotonic,
        subscribe=live.start,
        cache=None,
    ):
        self.plugin, self.download, self.launch = plugin, download, launch
        self.clock, self.timer = clock, timer
        self.cache = cache
        self.log_path = None
        if cache and cache.parent.name == META['id'] and cache.parent.parent.name == 'plugin-data':
            self.log_path = cache.parents[2] / 'paths.log'
        self.use_log = self.log_path is not None
        self.logged = []
        self.log_stamp = None
        self.rows = read_cache(cache, clock()) if cache else []
        self.visible, self.hits = [], []
        self.opened = self.busy = self.capped = self.mapped = False
        self.auto = True
        self.subscribe = subscribe
        self.stream = None
        self.live_status = 'Paused'
        self.generation = 0
        self.overview = False
        self.updated = self.selected = None
        self.next_request = self.offset = 0
        self.page = 1
        self.error = self.query = ''
        self.history_count = 0
        self.window, self.scope, self.band = DEFAULT_WINDOW, SCOPES[0], 'All bands'
        plugin.on_ready(self.ready)
        plugin.on_window_raise(self.show)
        plugin.on_tab_closed(self.closed)
        plugin.on_shutdown(self.pause)
        plugin.on_control(self.control)
        plugin.on_menu(self.menu)
        plugin.on_pointer(self.pointer)
        plugin.on_paint(self.paint)
        plugin.on_station(lambda *_: self.update())

    def ready(self):
        if self.plugin.has_tabs:
            self.plugin.set_menu([menu_item('data2g-search', 'Show DATA2G spots')])
            self.show()
            self.plugin.after(30, self.tick)

    def show(self):
        if not self.plugin.has_tabs:
            return
        if not self.opened:
            self.opened = True
            self.plugin.open_tab(TAB, 'Spots', canvas=ui.canvas(background='#101b29'))
        else:
            self.plugin.update_tab(TAB, focus=True)
        if self.auto:
            self.listen()
        if self.auto or self.updated is None:
            self.refresh()
        self.update()

    def closed(self, tab):
        if tab == TAB:
            self.opened = False
            self.pause()
            self.clear_layer()

    def listen(self):
        if self.stream is not None:
            return
        generation = self.generation
        self.live_status = 'Connecting'

        def deliver(status, spot):
            self.plugin.call_soon(self.received, generation, status, spot)

        self.stream = self.subscribe(deliver)

    def pause(self):
        self.generation += 1
        self.live_status = 'Paused'
        if self.stream is not None:
            self.stream.set()
            self.stream = None

    def received(self, generation, status, spot):
        if generation != self.generation:
            return
        self.live_status = status
        if spot and -60 <= self.clock() - spot.time <= RETENTION:
            self.ingest([spot])
        self.update()

    def ingest(self, reports):
        now = self.clock()
        fresh = merge(s for s in (*self.rows, *reports) if -60 <= now - s.time <= RETENTION)
        if fresh != self.rows:
            self.rows = fresh
            if self.cache:
                try:
                    write_cache(self.cache, self.rows)
                except OSError as exc:
                    self.plugin.log(f'Spots cache unavailable: {exc}')

    def tick(self):
        if self.opened:
            if self.auto and (self.updated is None or self.clock() - self.updated >= AUTO_INTERVAL):
                self.refresh()
            self.update()
        self.plugin.after(30, self.tick)

    def refresh(self):
        if self.busy or self.timer() < self.next_request:
            return
        self.busy = True
        self.next_request = self.timer() + INTERVAL

        def worker():
            try:
                data = self.download(META['version'])
            except HTTPError as exc:
                exc.close()
                retry = exc.headers.get('Retry-After', '') if exc.headers else ''
                delay = int(retry) if retry.isascii() and retry.isdigit() and len(retry) < 9 else 0
                if exc.code == 429:
                    delay = max(900, delay)
                message = 'PSK Reporter rate limit' if exc.code == 429 else 'History request failed'
                self.plugin.call_soon(self.finish, None, f'{message} (HTTP {exc.code})', delay)
            except Exception as exc:
                self.plugin.call_soon(self.finish, None, str(exc)[:90] or 'Feed unavailable')
            else:
                self.plugin.call_soon(self.finish, data, '')

        self.launch(worker)

    def finish(self, data, error, delay=0):
        if delay:
            self.next_request = max(self.next_request, self.timer() + delay)
        self.busy, self.error = False, error
        if data is not None:
            rows, self.capped = data
            self.history_count = len(rows)
            self.ingest(rows)
            self.updated = self.clock()
        self.update()

    def sources(self, now):
        if not self.use_log:
            return self.rows
        try:
            stamp = self.log_path.stat().st_mtime_ns
            if stamp != self.log_stamp:
                self.logged = heard_by(self.log_path, now)
                self.log_stamp = stamp
        except OSError:
            self.logged, self.log_stamp = [], None
        # A public report includes the actual TX. Prefer that copy.
        seen = {(s.time, s.rx, s.hz) for s in self.rows}
        extra = [s for s in self.logged if (s.time, s.rx, s.hz) not in seen]
        return sorted(self.rows + extra, key=lambda s: s.time, reverse=True)

    def matches(self, spot, now):
        if not -60 <= now - spot.time <= WINDOWS[self.window]:
            return False
        if self.band != 'All bands' and self.band != spot.band:
            return False
        call = (self.plugin.call or '').upper()
        if self.scope == 'Heard me' and spot.tx not in (call, 'LOCAL'):
            return False
        if self.scope == 'I heard' and spot.rx != call:
            return False
        return any(
            self.query in value.upper() for value in (spot.tx, spot.rx, spot.tx_grid, spot.rx_grid)
        )

    def menu(self, item, call, source):
        if item == 'data2g-search' and call:
            self.scope, self.band, self.window = SCOPES[0], 'All bands', '24h'
            self.query, self.offset, self.selected = call.upper(), 0, None
            self.show()

    def control(self, tab, control, value, what):
        if tab != TAB:
            return
        choices = {'scope': SCOPES, 'band': ('All bands', *BANDS, 'Other'), 'window': WINDOWS}
        if control in choices and isinstance(value, str):
            value = value.replace('_', ' ')
        if control in choices and value in choices[control]:
            setattr(self, control, value)
        elif control == 'search':
            self.query = value.strip().upper()[:24]
        elif control == 'log':
            self.use_log = self.log_path is not None and bool(value)
            self.logged, self.log_stamp = [], None
        elif control == 'overview':
            self.overview = bool(value)
            self.selected = None
        elif control == 'auto':
            self.auto = bool(value)
            if self.auto:
                self.listen()
                self.refresh()
            else:
                self.pause()
        elif control == 'refresh':
            self.refresh()
        elif control in ('prev', 'next'):
            self.scroll(self.page if control == 'next' else -self.page)
            return
        elif control == 'reset':
            self.query, self.scope, self.band, self.window = '', SCOPES[0], 'All bands', DEFAULT_WINDOW
        else:
            return
        if control not in ('auto', 'refresh', 'overview'):
            self.offset, self.selected = 0, None
        self.update()

    def scroll(self, delta):
        self.offset = min(max(0, len(self.visible) - self.page), max(0, self.offset + delta))
        self.plugin.refresh(TAB, 'main')

    def pointer(self, event):
        if event.tab != TAB:
            return
        if event.what == 'wheel' and event.wheel:
            self.scroll(-3 if event.wheel > 0 else 3)
        elif event.what == 'down' and event.button == 'left':
            for top, spot in self.hits:
                if top <= event.y < top + 34:
                    self.selected = None if self.selected == spot else spot
                    self.update()
                    break

    def clear_layer(self):
        if self.mapped:
            self.plugin.globus_remove(TAB)
            self.mapped = False

    def draw_path(self):
        if not self.plugin.has_globus:
            return
        rows = [self.selected] if self.selected else self.visible if self.overview else []
        marks, paths, dots = [], set(), set()
        for spot in rows:
            pair = spot.tx_grid, spot.rx_grid
            tip = f'{spot.tx} → {spot.rx} · {spot.band} · {utc(spot.time)} UTC'
            if all(pair) and pair[0] != pair[1] and pair not in paths:
                paths.add(pair)
                marks.append(
                    globus.path(*pair, colour='#51d4ef', width=2 if self.selected else 1, tip=tip[:80])
                )
            for grid, role, colour in [
                (spot.tx_grid, 'TX', '#51d4ef'),
                (spot.rx_grid, 'RX', '#ffbc59'),
            ]:
                if grid and grid not in dots:
                    dots.add(grid)
                    marks.append(
                        globus.point(
                            grid,
                            size=5 if self.selected else 3,
                            colour=colour,
                            tip=f'{role} {grid} · {tip}'[:80],
                        )
                    )
            if len(paths) >= 20 or len(dots) >= 40:
                break
        if marks:
            self.plugin.globus_layer(TAB, 'DATA2G spots', marks)
            self.mapped = True
        else:
            self.clear_layer()

    def update(self):
        if not self.opened:
            return
        now = self.clock()
        if self.rows and now - self.rows[-1].time > RETENTION:
            self.ingest([])
        self.visible = [s for s in self.sources(now) if self.matches(s, now)]
        self.hits = []
        if self.selected not in self.visible:
            self.selected = None
        self.draw_path()

        def menu(key, options):
            current = getattr(self, key)
            return ui.menu(
                key, current, [ui.item(v.replace(' ', '_'), v, checked=v == current) for v in options]
            )

        wait = max(0, int(self.next_request - self.timer() + 0.99))
        refresh = 'Loading…' if self.busy else f'{wait // 60}:{wait % 60:02}' if wait else 'Refresh'
        toolbar = [
            menu('scope', SCOPES),
            menu('window', WINDOWS),
            menu('band', ('All bands', *BANDS, 'Other')),
            ui.button(
                'refresh',
                refresh,
                enabled=not self.busy and not wait,
                tip='PSK Reporter refresh cooldown',
            ),
            ui.check('auto', 'Auto', self.auto, tip='Live DATA2G and 15-minute history refreshes'),
        ]
        if self.plugin.has_globus:
            toolbar.append(
                ui.check(
                    'overview',
                    'Globus',
                    self.overview,
                    tip='Map up to 20 recent paths. Select a row to isolate it.',
                )
            )
        bottom = [
            ui.entry('search', self.query, placeholder='Call or grid', max=24, live=True),
            ui.button('reset', 'Reset'),
            ui.stretch(),
            ui.button('prev', 'Previous'),
            ui.button('next', 'Next'),
        ]
        if self.log_path:
            bottom.insert(
                2,
                ui.check(
                    'log',
                    'Ragtime log',
                    self.use_log,
                    tip='Include PSK Reporter heard-by entries from paths.log. LOCAL means this station.',
                ),
            )
        status = 'PSK Reporter · ' + self.live_status
        count = sum(s.tx == 'LOCAL' for s in self.visible)
        if count:
            status += f' · {count} from Ragtime log'
        if self.updated is not None:
            status += f' · History {self.history_count} at {utc(self.updated)} UTC'
        if self.capped or len(self.rows) >= LIMIT:
            status += f' · {LIMIT} report limit'
        if self.error:
            status += ' · ' + self.error
        if not self.error:
            status += ' · Data by Philip Gladstone · Live feed by Tom Fanning M0LTE'
        self.plugin.update_tab(TAB, toolbar=toolbar, bottom=bottom, status=status)
        self.plugin.refresh(TAB, 'main')

    def paint(self, canvas):
        if canvas.tab != TAB or canvas.layer != 'main':
            return
        paint(self, canvas)


def make_plugin(**kwargs):
    plugin = Plugin(app=META['app'], name=META['name'], version=META['version'])
    plugin.spots = Browser(plugin, **kwargs)
    return plugin


if __name__ == '__main__':
    folder = os.environ.get('RAGTIME_DATA_DIR')
    cache = Path(folder) / 'recent-spots.json' if folder else None
    raise SystemExit(make_plugin(cache=cache).run())
