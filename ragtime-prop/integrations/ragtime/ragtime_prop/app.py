"""Native Ragtime propagation tab. All state and SDK calls use the event thread."""
import threading
import time
import math
from ragtime_plugin import globus
import webbrowser
from ragtime_plugin import Plugin, ui, menu_item
from .charts import CHARTS, BASE, fetch_chart
from .map_view import MapView

TAB = 'propagation'
APP = 0xF102  # Experimental/local app ID; no over-the-air protocol.
VERSION = '0.1.12'
INTERVAL = 900


class PropagationTab:
    def __init__(self, plugin, fetch=fetch_chart, launch=None):
        self.plugin, self.fetch = plugin, fetch
        self.launch = launch or self._thread
        self.kind = 'muf'
        self.charts = {}
        self.uploaded = set()
        self.busy = set()
        self.errors = {}
        self.opened = False
        self.auto = True
        self.path_lines = ['Select a point in Globus to see its path MUF.']
        self.map_view = MapView()
        self.stations = {}
        self.show_stations = self.show_labels = self.show_path = True
        self.age = '3600'
        self.press = None
        self.pending_call = ''
        self.pending_grid = ''
        self.grid_error = ''
        plugin.on_menu(self.station_menu)
        plugin.on_message(self.heard)
        plugin.on_globus_click(self.observe_click)
        plugin.on_globus_menu(lambda item, click: self.observe_click(click) if item == 'prop-path-select' else None)
        plugin.on_ready(self.ready)
        plugin.on_window_raise(self.show)
        plugin.on_control(self.control)
        plugin.on_tab_closed(self.closed)
        plugin.on_paint(self.paint)
        plugin.on_pointer(self.pointer)
        plugin.on_station(self.station_changed)

    @staticmethod
    def _thread(fn):
        threading.Thread(target=fn, daemon=True, name='prop-chart').start()

    def ready(self):
        self.plugin.set_menu([menu_item('prop-station-path', 'Show path MUF')])
        self.map_view.centre_home(self.plugin.locator)
        if self.plugin.has_tabs:
            self.show()
            self.plugin.after(INTERVAL, self.tick)
            self.plugin.after(60, self.station_tick)
        else:
            self.plugin.log('Ragtime Prop requires a Ragtime version with native plugin tabs.')

    def toolbar(self):
        return [ui.choice('chart', [ui.option(k, title) for k, (title, _) in CHARTS.items()], value=self.kind),
                ui.button('refresh', 'Refresh', enabled=self.kind not in self.busy),
                ui.check('auto', 'Auto refresh · 15 min', self.auto),
                ui.button('zoom-in', '+'), ui.button('zoom-out', '−'),
                ui.button('home', 'Home'), ui.button('full-map', 'Full map'),
                ui.menu('layers', 'Layers', [
                    ui.item('stations', 'Stations', checked=self.show_stations),
                    ui.item('labels', 'Station labels', checked=self.show_labels),
                    ui.item('path', 'Selected path', checked=self.show_path),
                    ui.separator(), ui.item('clear-path', 'Clear path')]),
                ui.menu('age', {'900': '15 min', '3600': '1 hour', '86400': '24 hours'}[self.age],
                        [ui.item(age, label, checked=self.age == age) for age, label in
                         [('900', '15 minutes'), ('3600', '1 hour'), ('86400', '24 hours')]]),
                ui.stretch(), ui.button('source', 'Open KC2G')]

    def bottom(self):
        return [ui.label('Click this map or Globus for Path MUF; Shift-click to clear. Stations: received plugin messages and globe selections only.'),
                ui.label('Map: wheel to zoom · drag to pan · Home centers your station · Full map shows the legend.'),
                ui.label('Charts: KC2G · supported by WWROF · ionosonde data via GIRO / INGV'),
                ui.label('MUF: 3000 km paths. foF2: vertical incidence / NVIS. Frequencies in MHz.')]

    def location_controls(self):
        if not self.pending_call:
            return []
        return [ui.label('Station: ' + self.pending_call),
                ui.label('Enter its grid or select its dot on Globus.'),
                ui.entry('station-grid', self.pending_grid, placeholder='Grid, e.g. CN85pm', max=6, live=True),
                ui.label(self.grid_error or 'The station menu supplies no location.'),
                ui.button('station-grid-use', 'Show path'),
                ui.button('station-grid-cancel', 'Cancel')]

    def station_menu(self, item, call, source):
        if item != 'prop-station-path' or not call:
            return
        self.visible_stations()
        station = self.stations.get(call)
        self.pending_call = '' if station else call
        self.pending_grid = self.grid_error = ''
        self.plugin.path_overlay.selected(call, station['locator'] if station else '')
        self.show()
        self.update()

    def remember(self, call, locator, heard=None, source='globe'):
        locator = globus.tidy_locator(locator)
        call = ''.join(c for c in (call or '') if c.isprintable())[:32]
        if not locator or not call or call == self.plugin.call:
            return
        old = self.stations.get(call, {})
        self.stations[call] = dict(call=call, locator=locator, seen=time.time(),
                                   heard=heard if heard is not None else old.get('heard'), source=source)
        while len(self.stations) > 500:
            del self.stations[next(iter(self.stations))]
        self.update()

    def station_tick(self):
        self.visible_stations()
        if self.opened:
            self.plugin.refresh(TAB, 'main')
        self.plugin.after(60, self.station_tick)

    def heard(self, message):
        stamp = message.heard
        if type(stamp) not in (int, float) or not math.isfinite(stamp):
            stamp = time.time()
        self.remember(message.sender, message.locator, min(stamp, time.time()), source='message')

    def observe_click(self, click):
        if click.station and not click.shift:
            self.remember(click.station, click.locator)

    def visible_stations(self):
        now = time.time()
        for call, station in list(self.stations.items()):
            if now - max(station['seen'], station['heard'] or 0) > 86400:
                del self.stations[call]
        return [dict(s, colour=('#48df91' if now-s['heard'] < 900 else '#ffd166')
                     if s['heard'] is not None else '#c2a5ff')
                for s in self.stations.values()
                if now-(s['heard'] if s['heard'] is not None else s['seen']) <= int(self.age)]

    def select_map(self, x, y):
        location = self.map_view.location(x, y)
        if not location:
            return
        hits = [(math.hypot(x-px, y-py), station) for px, py, station in self.map_view.hits]
        nearest = min(hits, key=lambda hit: hit[0]) if hits else None
        if nearest and nearest[0] <= 10:
            station = nearest[1]
            call, locator = station['call'], station['locator']
        else:
            locator = globus.locator_of(*location)
            call = locator
        self.plugin.path_overlay.selected(call, locator)

    def station_changed(self, *_):
        self.map_view.centre_home(self.plugin.locator)
        self.update()

    def pointer(self, event):
        if event.tab != TAB:
            return
        if event.what == 'down' and event.button == 'left' and self.map_view.location(event.x, event.y):
            self.press = event.x, event.y
        elif event.what == 'move' and self.press and math.hypot(event.x-self.press[0], event.y-self.press[1]) > 4:
            self.press = None
        elif event.what == 'leave':
            self.press = None
        elif event.what == 'up' and event.button == 'left' and self.press:
            start, self.press = self.press, None
            if math.hypot(event.x-start[0], event.y-start[1]) <= 4:
                if event.shift:
                    self.plugin.path_overlay.selected('', '')
                else:
                    self.select_map(event.x, event.y)
        if event.what == 'double' and event.button == 'left':
            viewport = self.map_view.viewport
            if viewport and viewport[1] <= event.y < viewport[1]+viewport[3]:
                self.map_view.centre_home(self.plugin.locator)
                self.update()
        elif self.map_view.pointer(event):
            if self.opened:
                self.plugin.refresh(TAB, 'main')

    def status(self):
        chart = self.charts.get(self.kind)
        if self.kind in self.busy:
            return 'Refreshing chart…' + (' Previous chart remains visible.' if chart else '')
        if self.kind in self.errors:
            return ('Refresh failed — previous chart may be stale. ' if chart else 'Chart unavailable. ') + self.errors[self.kind]
        if chart:
            if chart.map_bounds is None:
                return 'Retrieved ' + chart.fetched + ' · Full chart shown; geographic zoom unavailable for this chart.'
            return 'Retrieved ' + chart.fetched + ' · Measurement/model time is printed on the chart.'
        return 'Waiting for chart'

    def show(self):
        if not self.plugin.has_tabs:
            return
        reopening = not self.opened
        if self.opened:
            self.plugin.update_tab(TAB, focus=True)
        else:
            self.opened = True
            self.plugin.open_tab(TAB, 'Propagation', toolbar=self.toolbar(), bottom=self.bottom(),
                                 side=self.location_controls(), status=self.status(), canvas=ui.canvas(background='@face'))
        if (reopening or self.kind not in self.charts) and self.kind not in self.busy:
            self.refresh()

    def update(self):
        if self.opened:
            self.plugin.update_tab(TAB, toolbar=self.toolbar(), side=self.location_controls(), status=self.status())
            self.plugin.refresh(TAB, 'main')

    def path_changed(self, lines):
        self.path_lines = list(lines)
        overlay = self.plugin.path_overlay
        if self.pending_call and (overlay.remote or overlay.call != self.pending_call):
            self.pending_call = ''
        if self.pending_call:
            self.path_lines = ['Location needed for %s: enter its grid or select its dot on Globus.' % self.pending_call]
        if overlay.remote and globus.tidy_locator(self.plugin.locator):
            from .profile import route_geometry
            geometry = route_geometry(self.plugin.locator, overlay.remote)
            station = self.stations.get(overlay.call)
            detail = ''
            if station:
                detail = ('Last heard %d min ago' % max(0, (time.time()-station['heard'])/60)
                          if station['heard'] is not None else
                          ('Entered grid' if station.get('source') == 'manual' else 'Globus selection') +
                          ' · reception time unavailable')
            self.path_lines.append('%.0f km · initial bearing %.0f°%s' %
                                   (geometry[3], math.degrees(geometry[2]) % 360,
                                    ' · '+detail if detail else ''))
        self.update()

    def refresh(self):
        kind = self.kind
        if kind in self.busy:
            return
        self.busy.add(kind)
        self.update()

        def work():
            try:
                chart = self.fetch(kind)
            except Exception as exc:
                self.plugin.call_soon(self.finished, kind, None, str(exc)[:220])
            else:
                self.plugin.call_soon(self.finished, kind, chart, None)
        self.launch(work)

    def finished(self, kind, chart, error):
        if not self.plugin.running:
            return
        if error:
            self.busy.discard(kind)
            self.errors[kind] = error
            self.update()
            return

        def uploaded(_):
            self.busy.discard(kind)
            self.charts[kind] = chart
            self.uploaded.add(kind)
            self.errors.pop(kind, None)
            self.update()

        def failed(error):
            self.finished(kind, None, 'Ragtime could not load the chart: ' + str(error))

        # Keep the old image until the host accepts its replacement.
        import base64
        self.plugin.request('tab.image', {'image': 'prop-' + kind,
                            'png': base64.b64encode(chart.png).decode('ascii')},
                            on_result=uploaded, on_error=failed)

    def tick(self):
        self.visible_stations()
        self.update()
        if self.auto and self.opened:
            self.refresh()
        self.plugin.after(INTERVAL, self.tick)

    def control(self, tab, control, value, what):
        if tab != TAB:
            return
        if control == 'station-grid':
            self.pending_grid = str(value or '')[:6]
        elif control == 'station-grid-use' and self.pending_call:
            locator = globus.tidy_locator(self.pending_grid)
            if not locator:
                self.grid_error = 'Use a valid 4- or 6-character grid.'
                self.update()
                return
            call, self.pending_call = self.pending_call, ''
            self.remember(call, locator, source='manual')
            self.plugin.path_overlay.selected(call, locator)
        elif control == 'station-grid-cancel':
            self.pending_call = ''
            self.plugin.path_overlay.selected('', '')
        elif control == 'layers':
            if value == 'clear-path':
                self.plugin.path_overlay.selected('', '')
                return
            attr = {'stations': 'show_stations', 'labels': 'show_labels', 'path': 'show_path'}.get(value)
            if attr:
                setattr(self, attr, not getattr(self, attr))
            self.update()
        elif control == 'age' and value in ('900', '3600', '86400'):
            self.age = value
            self.update()
        elif control == 'clear-path':
            self.plugin.path_overlay.selected('', '')
        elif control == 'chart' and value in CHARTS:
            self.kind = value
            self.update()
            # Fetch on selection, including previously viewed charts.
            self.refresh()
        elif control == 'refresh':
            self.refresh()
        elif control == 'auto':
            self.auto = bool(value)
            self.update()
        elif control == 'source':
            url = BASE + ('/fof2/' if self.kind == 'fof2' else '/')
            self.launch(lambda: webbrowser.open(url))
        elif control == 'home':
            self.map_view.centre_home(self.plugin.locator)
            self.update()
        elif control == 'full-map':
            self.map_view.overview, self.map_view.drag = True, None
            self.update()
        elif control in ('zoom-in', 'zoom-out'):
            if self.map_view.zoom_at(1.25 if control == 'zoom-in' else .8):
                self.update()

    def closed(self, tab):
        if tab == TAB:
            self.opened = False
            self.map_view.drag = None

    def paint(self, canvas):
        if canvas.tab != TAB or canvas.layer != 'main':
            return
        import textwrap
        station_note = 'Stations: %d · green <15 min · gold older · purple = selected/entered location (not a reception)' % len(self.visible_stations())
        lines = []
        for index, line in enumerate(self.path_lines + [station_note]):
            primary = index == 0
            for part in textwrap.wrap(line, max(12, int((canvas.width - 32) / (9 if primary else 7)))):
                lines.append((part, primary))
        banner = 24 + sum(24 if primary else 18 for _, primary in lines)
        canvas.pen('#122238')
        canvas.brush('#122238')
        canvas.rect(0, 0, canvas.width, banner)
        canvas.text_colour('#ffffff')
        y = 12
        for line, primary in lines:
            canvas.font(15 if primary else 12, bold=primary)
            canvas.text(16, y, line)
            y += 24 if primary else 18
        available_height = max(1, canvas.height - banner)
        chart = self.charts.get(self.kind)
        if chart and self.kind in self.uploaded:
            self.map_view.paint(canvas, chart, 'prop-' + self.kind,
                                (0, banner, canvas.width, available_height), self.plugin.call)
            self.map_view.overlays(canvas, self.visible_stations() if self.show_stations else [],
                                   self.plugin.path_overlay, self.show_labels, self.show_path)
        else:
            self.map_view.origin = None
            self.map_view.hits = []
            canvas.push()
            canvas.translate(0, banner)
            canvas.text_colour('@face_text')
            canvas.font(22, bold=True)
            canvas.text(24, 28, CHARTS[self.kind][0])
            canvas.font(14)
            canvas.text(24, 76, 'Loading propagation chart…' if self.kind in self.busy else 'No chart loaded. Use Refresh to try again.')
            error = self.errors.get(self.kind)
            if error:
                # Keep failures readable even when the host clips its status bar.
                import textwrap
                for index, line in enumerate(textwrap.wrap(error, max(24, int((canvas.width - 48) / 8)))):
                    canvas.text(24, 106 + index * 22, line)
            else:
                canvas.text(24, 106, 'An internet connection is required for live charts.')
            canvas.pop()


def make_plugin(path_fetch=None, profile_fetch=None, **kwargs):
    plugin = Plugin(app=APP, name='Ragtime Prop', version=VERSION)
    plugin.propagation = PropagationTab(plugin, **kwargs)
    from .path_muf import PathOverlay
    options = {"fetch": path_fetch} if path_fetch is not None else {}
    plugin.path_overlay = PathOverlay(plugin, plugin.propagation.launch,
                                     profile_fetch=profile_fetch,
                                     changed=plugin.propagation.path_changed, **options)
    return plugin
