"""Native Ragtime propagation tab. All state and SDK calls use the event thread."""
import re
import textwrap
import threading
import time
import math
from ragtime_plugin import globus
import webbrowser
from ragtime_plugin import Plugin, ui, menu_item
from . import VERSION, recent, signals
from .charts import BASE, fetch_chart
from . import next_maps
from .map_view import MapView
from . import forecast, outlook
from .kc2g import display, reliability
from .planner import Planner, PAGES
from .planning import bottleneck, stamp, transition, trend

CHARTS = {**next_maps.TITLES, 'classic-muf':'Classic MUF', 'classic-fof2':'Classic foF2'}
TAB = 'propagation'
APP = 0xF102  # Experimental/local app ID; no over-the-air protocol.
INTERVAL = 900
MANUAL_COOLDOWN = 300
AGES = {'900': '15 min', '3600': '1 hour', '86400': '24 hours', str(recent.SPAN): '14 days'}


class PropagationTab:
    def __init__(self, plugin, fetch=None, launch=None, log_path=None):
        self.plugin, self.fetch = plugin, fetch
        self.launch = launch or self._thread
        self.planner = Planner(self)
        self.signals = signals.Signals(self)
        self.band = '20m'
        self.muf_graph = False
        self.selected_hour = self.forecast_grid = None
        self.forecast_path = None
        self.alert = self.outlook_pending = False
        self.was_open = None
        self.kind = 'muf'
        self.map_hour = 0
        self.map_requests = {}
        self.map_settings = {}
        self.charts = {}
        self.uploaded = set()
        self.busy = set()
        self.errors = {}
        self.opened = False
        self.auto = True
        self.manual_cooldown = False
        self.path_lines = ['Enter a grid or select a point on the map or Globus.']
        self.banner_metrics = {}
        self.map_view = MapView()
        self.log_path = log_path
        self.log_stamp = None
        self.recent = {}
        self.stations = {}
        self.show_stations = self.show_labels = self.show_path = True
        self.show_mhz = True
        self.age = str(recent.SPAN)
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
        self.plugin.set_menu([menu_item('prop-station-path', 'Show path forecast')])
        self.map_view.centre_home(self.plugin.locator)
        if self.plugin.has_tabs:
            self.show()
            self.plugin.after(INTERVAL, self.tick)
            self.plugin.after(60, self.station_tick)
        else:
            self.plugin.log('Ragtime Prop requires a Ragtime version with native plugin tabs.')

    def toolbar(self):
        controls = self.view_controls()
        controls.insert(1, ui.button('grid', 'Grid…', tip='Enter a destination Maidenhead grid'))
        if self.kind in CHARTS:
            controls.insert(2, ui.menu('maps', 'Maps', [
                ui.item(k, label, checked=self.kind==k) for k,label in CHARTS.items()]))
            if self.kind in ('pr','bcr'):
                controls.insert(3,self.planner.band_menu())
        for item in controls:
            if item.get('id') in ('refresh', 'reload'):
                item['tip'] = 'Manual refresh is available once every 5 minutes'
                if self.manual_cooldown:
                    item['enabled'] = False
        return controls

    def allow_manual_refresh(self):
        self.manual_cooldown = False
        self.update()

    def view_controls(self):
        views = ui.choice('chart', [ui.option('muf', 'MUF'), ui.option('fof2', 'foF2'),
                                    ui.option('forecast', 'Forecast')], value=self.kind if self.kind in ("muf","fof2","forecast") else None)
        if self.kind in PAGES:
            return self.planner.toolbar(views)
        if self.kind == 'forecast':
            return [views, ui.button('refresh', 'Refresh'),
                    self.planner.band_menu(),
                    ui.check('alert', 'Alert', self.alert, enabled=bool(self.plugin.path_overlay.remote),
                             tip='Notify on a predicted opening for this path and band'),
                    ui.menu('forecast-tools', 'More', [
                        ui.item('muf-graph', 'Path MUF graph (MHz)', checked=self.muf_graph),
                        *self.planner.menu(), ui.separator(),
                        ui.item('segments','Hourly path details'),
                        ui.item('windows', 'Contact windows'),
                        ui.item('outlook', 'NOAA three-day outlook', enabled=not self.outlook_pending),
                        ui.separator(), ui.item('clear-path', 'Clear path')])]
        return [views, ui.menu('tools', 'Plan', self.planner.menu()),
                ui.menu('layers', 'Layers', [
                    ui.item('aurora','NOAA aurora',checked=self.planner.layer=='aurora'),
                    ui.item('drap','NOAA D-layer absorption',checked=self.planner.layer=='drap'),
                    ui.item('stations', 'Stations', checked=self.show_stations),
                    ui.item('colour', 'Color by SNR', checked='colour' in self.signals.options,
                            enabled=self.signals.allowed),
                    ui.item('mhz', 'MHz labels', checked=self.show_mhz),
                    ui.item('labels', 'Station labels', checked=self.show_labels),
                    ui.item('path', 'Selected path', checked=self.show_path),
                    ui.separator(), ui.item('clear-path', 'Clear path')]),
                ui.button('refresh', 'Refresh', enabled=self.kind not in self.busy),
                ui.check('auto', 'Auto', self.auto, tip='Refresh maps every 15 minutes'),
                ui.button('zoom-in', '+'), ui.button('zoom-out', '−'),
                ui.button('home', 'Home'), ui.button('full-map', 'Full map'),
                ui.menu('age', AGES[self.age], [ui.item(age, label, checked=self.age == age)
                                               for age, label in AGES.items()]),
                ui.stretch(), ui.button('source', 'Open KC2G')]

    def bottom(self):
        if self.kind in PAGES:
            return []
        if self.kind == 'forecast':
            return [ui.slider('hour',0,24,value=self.selected_hour or 0,live=True,label='Hours ahead'),
                    ui.label(f'BCR % · Blue ≤{self.planner.threshold}% · Amber qualifies · Green ≥90% · Dot unknown'),
                    ui.label('Path MUF in MHz · Band grid uses BCR' if self.muf_graph else
                             'Blue = BCR · Pink = MUF probability · Dashed = BCR threshold')]
        if self.kind in next_maps.TITLES:
            return [ui.slider('map-hour',0,24,value=self.map_hour,label='Map hours ahead'),
                    ui.label('Wheel to zoom · Drag to pan · Shift-click to clear the path'),
                    ui.label('KC2G Next · WWROF · GIRO / INGV · Natural Earth')]
        return [ui.label('Use Grid… or click the map or Globus for a forecast. Shift-click to clear.'),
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
        station = self.lookup(call)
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
        self.load_recent()
        self.visible_stations()
        if self.opened:
            if self.planner.layer and self.kind in CHARTS:
                self.plugin.update_tab(TAB, status=self.status())
            self.plugin.refresh(TAB, 'main')
        self.plugin.after(60, self.station_tick)

    def heard(self, message):
        stamp = message.heard
        if type(stamp) not in (int, float) or not math.isfinite(stamp):
            stamp = time.time()
        self.remember(message.sender, message.locator, min(stamp, time.time()), source='message')

    def observe_click(self, click):
        if click.station and not click.shift and not self.lookup(click.station):
            self.remember(click.station, click.locator)

    def load_recent(self):
        if not self.log_path:
            return
        try:
            stamp = self.log_path.stat().st_mtime_ns
            if stamp != self.log_stamp:
                self.recent = recent.read(self.log_path, time.time())
                self.log_stamp = stamp
        except OSError:
            self.recent = {}
            self.log_stamp = None

    def lookup(self, call):
        self.load_recent()
        return self.known_stations().get(call.upper())

    def known_stations(self):
        now = time.time()
        known = {call: s for call, s in self.recent.items()
                 if now - min(s['seen'], s['located']) <= recent.SPAN}
        for call, station in list(self.stations.items()):
            if now - max(station['seen'], station['heard'] or 0) > 86400:
                del self.stations[call]
                continue
            previous = known.get(call)
            if not previous:
                known[call] = station
                continue
            newer = previous['located'] > station['seen'] and station['source'] != 'manual'
            known[call] = dict(previous if newer else station,
                               heard=max(previous['heard'] or 0, station['heard'] or 0) or None)
        self.signals.merge(known)
        known.pop(self.plugin.call.upper(), None)
        return known

    def visible_stations(self):
        now = time.time()
        rows = sorted(self.known_stations().values(), key=lambda s: s['heard'] or s['seen'], reverse=True)
        def marker(s):
            if 'colour' in self.signals.options:
                return signals.colour(s.get('snr'))
            if s['heard'] is None:
                return '#c2a5ff'
            return '#48df91' if now-s['heard'] < 900 else '#ffd166'
        return [dict(s, colour=marker(s)) for s in rows[:500]
                if now-(s['heard'] or s['seen']) <= int(self.age)]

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
        if self.kind in PAGES:
            self.planner.load()
        if self.kind in next_maps.LOCAL:
            self.refresh()
        self.update()

    def pointer(self, event):
        if event.tab != TAB:
            return
        if self.kind in PAGES:
            self.planner.click(event)
            return
        if self.kind == 'forecast':
            if self.forecast_grid and event.what == 'down' and event.button == 'left':
                left, grid, step, row = self.forecast_grid
                i, j = int((event.x-left)//step), int((event.y-grid)//row)
                if 0 <= i < 25 and 0 <= j < len(self.planner.bands):
                    self.selected_hour = i
                    self.select_band(list(self.planner.bands)[j])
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
        extra = self.planner.status()
        if extra and (self.kind in PAGES or self.kind not in self.errors):
            return extra
        if self.kind == 'forecast':
            overlay = self.plugin.path_overlay
            if overlay.path_error:
                return 'Forecast unavailable · ' + overlay.path_error
            measured = self.signals.summary()
            if measured:
                return measured + ' · KC2G model values above'
            return f'KC2G Next · SSB {self.planner.power:g} W · Isotropic · Residential noise · 3 kHz · 6 dB'
        chart = self.charts.get(self.kind)
        if self.kind in self.busy:
            return 'Refreshing chart…' + (' Previous chart remains visible.' if chart else '')
        if self.kind in self.errors:
            return ('Refresh failed — previous chart may be stale. ' if chart else 'Chart unavailable. ') + self.errors[self.kind]
        if chart:
            if chart.map_bounds is None:
                return 'Retrieved ' + chart.fetched + ' · Full chart shown; geographic zoom unavailable for this chart.'
            if chart.legend:
                return 'KC2G Next · ' + chart.fetched + ' · Path summary uses current conditions'
            return 'Retrieved ' + chart.fetched + ' · Measurement/model time is printed on the chart.'
        return 'Waiting for chart'

    def show(self):
        if not self.plugin.has_tabs:
            return
        self.load_recent()
        reopening = not self.opened
        if self.opened:
            self.plugin.update_tab(TAB, focus=True)
        else:
            self.opened = True
            self.plugin.open_tab(TAB, 'Propagation', toolbar=self.toolbar(), bottom=self.bottom(),
                                 side=self.location_controls(), status=self.status(), canvas=ui.canvas(background='@face'))
        if self.kind in PAGES:
            self.planner.load()
        self.signals.permission()
        if self.kind in CHARTS and (reopening or self.kind not in self.charts) and self.kind not in self.busy:
            self.refresh()

    def update(self):
        if self.opened:
            self.plugin.update_tab(TAB, toolbar=self.toolbar(), bottom=self.bottom(), side=self.location_controls(), status=self.status())
            self.plugin.refresh(TAB, 'main')

    def path_changed(self, lines):
        self.path_lines = list(lines)
        overlay = self.plugin.path_overlay
        if self.forecast_path != overlay.key:
            self.forecast_path = overlay.key
            self.selected_hour = None
            self.alert = False
            self.was_open = None
        self.forecast_grid = None
        self.check_alert()
        if overlay.result and overlay.remote:
            self.planner.records.remember(overlay.key[0], overlay.remote, overlay.result,self.planner.power)
        if self.pending_call and (overlay.remote or overlay.call != self.pending_call):
            self.pending_call = ''
        if self.pending_call:
            self.path_lines = ['Location needed for %s: enter its grid or select its dot on Globus.' % self.pending_call]
        if overlay.remote and globus.tidy_locator(self.plugin.locator):
            from .profile import route_geometry
            geometry = route_geometry(self.plugin.locator, overlay.remote)
            station = self.known_stations().get(overlay.call)
            detail = ''
            if station and station['source'] != 'live':
                detail = ('Last heard %d min ago' % max(0, (time.time()-station['heard'])/60)
                          if station['heard'] is not None else
                          {'manual': 'Entered grid', 'recent': 'Recent Work'}.get(station.get('source'), 'Globus selection') +
                          ' · reception time unavailable')
            self.path_lines.append('%.0f km · initial bearing %.0f°%s' %
                                   (geometry[3], math.degrees(geometry[2]) % 360,
                                    ' · '+detail if detail else ''))
        self.update()

    def select_band(self, band, automatic=False):
        if not automatic:
            self.signals.options.discard('follow')
        if band != self.band:
            self.band = band
            if self.kind in ('bcr','pr'):
                self.refresh()
            self.alert = False
            self.was_open = None
            overlay = self.plugin.path_overlay
            if overlay.remote and self.planner.home:
                overlay.draw(overlay.result,overlay.path_error)
                return
        self.update()

    def check_alert(self):
        overlay = self.plugin.path_overlay
        result = overlay.result
        if not self.alert or not self.opened or not result or not result.forecast:
            return
        if abs(result.timestamp - overlay.clock()) > 3600:
            return
        status = forecast.state(result.forecast[0], self.planner.freq,self.planner.threshold)
        if status == 'unknown':
            return
        opened = status in ('inside', 'edge')
        notify = opened and self.was_open is False
        self.was_open = opened
        if notify:
            self.plugin.tell(f'{overlay.call} · {self.band} predicted above {self.planner.threshold}% BCR at '
                             + stamp(result.timestamp,self.planner.local) + ' ' + self.planner.zone + '.',
                             title='Predicted band opening', tab=TAB)

    def show_windows(self):
        overlay = self.plugin.path_overlay
        result = overlay.result
        if not result or not result.forecast or abs(result.timestamp - overlay.clock()) > 3600:
            text = 'Select a path with a current forecast first.'
        else:
            runs = forecast.windows(result.forecast, self.planner.freq,self.planner.threshold)
            text = ('Longest qualifying runs first · ' + self.planner.zone + '\n' + '\n'.join(forecast.window_label(r,self.planner.local) for r in runs)
                    if runs else 'No qualifying samples for this band.')
        self.plugin.tell(text, title=f'{self.band} · {overlay.call} · Predicted windows', tab=TAB)

    def details(self):
        o = self.plugin.path_overlay
        if not o.result or not o.result.forecast or abs(o.result.timestamp-o.clock())>3600:
            self.plugin.tell('Select a current path first.',tab=TAB)
            return
        hours = o.result.forecast
        event, span = transition(hours,self.planner.freq,o.clock(),self.planner.threshold)
        lines = [f'{event} · Duration {span}', 'Time · OPMUF (MHz) · BCR · change/h (pp) · lowest segment']
        for i,hour in enumerate(hours):
            when = stamp(hour.timestamp,self.planner.local,'%H:%M')
            lines.append(f'{when}   {hour.mhz()}   {display(reliability([hour],self.planner.freq))}   {trend(hours,i,self.planner.freq)}   {bottleneck(o.profile,hour.timestamp,self.planner.freq)}')
        self.plugin.tell('\n'.join(lines),title='Hourly BCR · '+self.planner.zone,tab=TAB)

    def show_outlook(self):
        if self.outlook_pending:
            return
        self.outlook_pending = True
        self.update()

        def done(text):
            self.outlook_pending = False
            if self.plugin.running and self.opened and self.kind == 'forecast':
                self.update()
                self.plugin.tell(text, title='NOAA · Three-day outlook', tab=TAB)

        def work():
            try:
                text = outlook.fetch_outlook()
            except Exception as exc:
                text = 'NOAA outlook unavailable. ' + str(exc)[:150]
            self.plugin.call_soon(done, text)
        self.launch(work)

    def refresh(self, *, refresh_path=False):
        kind = self.kind
        if refresh_path:
            self.load_recent()
        if refresh_path and kind in CHARTS and self.plugin.path_overlay.remote:
            self.plugin.path_overlay.refresh(force=True, bypass_cache=True)
        if kind == 'forecast':
            self.plugin.path_overlay.refresh(force=True, bypass_cache=True)
            return
        self.planner.load()
        if kind not in CHARTS:
            return
        settings = self.settings_for(kind)
        if self.map_settings.get(kind) != settings:
            self.charts.pop(kind,None)
            self.errors.pop(kind,None)
        if kind in self.busy:
            self.update()
            return
        self.map_requests[kind] = settings
        self.busy.add(kind)
        self.update()

        def work():
            try:
                if self.fetch:
                    chart = self.fetch(kind)
                elif kind.startswith('classic-'):
                    chart = fetch_chart(kind.removeprefix('classic-'))
                else:
                    chart = next_maps.fetch(kind,*settings)
            except Exception as exc:
                self.plugin.call_soon(self.finished, kind, None, str(exc)[:220])
            else:
                self.plugin.call_soon(self.finished, kind, chart, None)
        self.launch(work)

    def settings_for(self, kind):
        if kind not in next_maps.TITLES:
            return ()
        if kind not in next_maps.LOCAL:
            return (self.map_hour,None,None,None)
        return (self.map_hour,self.planner.home,self.band if kind in ('bcr','pr') else '20m',self.planner.power)

    def superseded(self,kind):
        if self.map_requests[kind] == self.settings_for(kind):
            return False
        self.busy.discard(kind)
        self.charts.pop(kind,None)
        if self.kind == kind:
            self.refresh()
        return True

    def finished(self, kind, chart, error):
        if not self.plugin.running or self.superseded(kind):
            return
        if error:
            self.busy.discard(kind)
            self.errors[kind] = error
            self.update()
            return

        def uploaded(_):
            if not self.plugin.running or self.superseded(kind):
                return
            self.map_settings[kind] = self.map_requests[kind]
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
        if self.opened and self.kind in ('planner','solar'):
            self.planner.load()
        if self.auto and self.opened and self.kind in CHARTS:
            self.refresh(refresh_path=True)
        self.plugin.after(INTERVAL, self.tick)

    def switch(self, value):
        self.press = self.map_view.drag = self.forecast_grid = None
        self.planner.hits = []
        self.planner.page = 0
        self.kind = value
        if value in PAGES:
            self.planner.load()
        self.update()
        if value in CHARTS:
            self.refresh()

    def enter_grid(self, draft='', error=''):
        def submitted(values):
            if values is None or not self.opened:
                return
            text = values.get('grid', '').strip()
            locator = globus.tidy_locator(text)
            if not locator:
                self.enter_grid(text, 'Invalid grid. Use four or six characters, such as CN85 or CN85pm.')
                return
            self.plugin.path_overlay.selected(locator, locator)
            if self.kind in ('planner', 'solar'):
                self.switch('forecast')

        self.plugin.ask('Destination grid',
                        [ui.text_field('grid', 'Maidenhead grid', value=draft, max=32)],
                        text=error or 'Enter a grid such as CN85 or CN85pm.',
                        ok='Show path', tab=TAB, on_answer=submitted)

    def control(self, tab, control, value, what):
        if tab != TAB:
            return
        if control == 'layers' and value == 'colour':
            control = 'signal-options'
        if self.signals.control(control, value):
            return
        if control == 'maps' and value in CHARTS:
            self.switch(value)
            return
        if control == 'map-hour' and self.kind in next_maps.TITLES:
            self.map_hour = min(24,max(0,int(value)))
            self.refresh()
            return
        if control == 'grid':
            self.enter_grid()
            return
        if control in ('refresh', 'reload'):
            if self.manual_cooldown or self.kind in self.busy:
                return
            self.manual_cooldown = True
            self.plugin.after(MANUAL_COOLDOWN, self.allow_manual_refresh)
            self.update()
        if self.planner.control(control, value):
            return
        if control == 'forecast-tools' and value == 'muf-graph':
            self.muf_graph = not self.muf_graph
            self.update()
            return
        if control == 'forecast-tools' and value == 'segments':
            self.details()
            return
        if control == 'forecast-tools' and value in ('windows', 'outlook', 'clear-path'):
            control = value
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
            attr = {'mhz': 'show_mhz', 'stations': 'show_stations', 'labels': 'show_labels', 'path': 'show_path'}.get(value)
            if attr:
                setattr(self, attr, not getattr(self, attr))
            self.update()
        elif control == 'age' and value in AGES:
            self.age = value
            self.update()
        elif control == 'clear-path':
            self.plugin.path_overlay.selected('', '')
        elif control == 'band' and value in self.planner.bands:
            self.select_band(value)
        elif control == 'alert':
            self.alert = bool(value) and bool(self.plugin.path_overlay.remote)
            self.was_open = None
            self.check_alert()
            self.update()
        elif control == 'windows':
            self.show_windows()
        elif control == 'outlook':
            self.show_outlook()
        elif control == 'chart' and (value in CHARTS or value == 'forecast'):
            self.switch(value)
        elif control == 'refresh':
            self.refresh(refresh_path=True)
        elif control == 'auto':
            self.auto = bool(value)
            self.update()
        elif control == 'source':
            url = BASE + '/next/'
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
            self.signals.permission()
            self.alert = False
            self.map_view.drag = None

    def banner_rows(self, texts, primary, canvas):
        # Keep segment labels with their values when a narrow panel needs a break.
        words = [re.findall(r'S[0-9]+ [0-9.—]+|\S+', line) for line in texts]
        key = (canvas.pixel_ratio, tuple(texts))
        cached = self.banner_metrics.get(primary)
        if not cached or cached[0] != key:
            widths = {}
            self.banner_metrics[primary] = (key, widths)
            samples = list(dict.fromkeys([' ', *texts, *(w for row in words for w in row)]))

            def measured(sizes):
                # A different path may have replaced this one while waiting.
                if self.banner_metrics[primary][1] is not widths or len(sizes) != len(samples):
                    return
                widths.update((text, size[0]) for text, size in zip(samples, sizes, strict=True))
                if self.opened:
                    self.plugin.refresh(TAB, 'main')

            if len(samples) <= 200:
                self.plugin.measure(samples, size=15 if primary else 12, bold=primary, on_result=measured)
        else:
            widths = cached[1]

        available = canvas.width - 32
        for text, row in zip(texts, words, strict=True):
            if not widths:
                # First paint, or a host without font measurements.
                yield from textwrap.wrap(text, max(12, int(available / (9 if primary else 7))))
            elif widths[text] <= available:
                yield text
            else:
                line = []
                used = 0
                for word in row:
                    if line and used + widths[word] > available:
                        yield ' '.join(line)
                        line = []
                        used = 0
                    line.append(word)
                    used += widths[word] + widths[' ']
                if line:
                    yield ' '.join(line)

    def paint(self, canvas):
        if canvas.tab != TAB or canvas.layer != 'main':
            return
        if self.kind == 'forecast':
            self.forecast_grid = forecast.paint(canvas, self.plugin.path_overlay, self.band, self.selected_hour, self.planner)
            return
        if self.kind in PAGES:
            self.planner.paint(canvas)
            return
        station_note = 'Stations: %d · green <15 min · gold older · purple = no local reception time' % len(self.visible_stations())
        if 'colour' in self.signals.options:
            station_note = 'RX dB · green ≥0 · gold ≥−10 · red <−10 · grey unknown'
        summary = self.signals.summary()
        path_lines = self.path_lines
        if summary and path_lines:
            path_lines = [*path_lines[:-1], path_lines[-1].split(' · Last heard')[0]]
        texts = path_lines + ([summary] if summary else []) + [station_note]
        lines = [(line, True) for line in self.banner_rows(texts[:1], True, canvas)]
        lines.extend((line, False) for line in self.banner_rows(texts[1:], False, canvas))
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
            if chart.legend:
                next_maps.legend(canvas,self.kind,chart,self.band,self.planner.power)
                available_height = max(1,available_height-48)
            self.map_view.paint(canvas, chart, 'prop-' + self.kind,
                                (0, banner, canvas.width, available_height), self.plugin.call, self.planner.image(),
                                show_mhz=self.show_mhz)
            self.map_view.overlays(canvas, self.visible_stations() if self.show_stations else [],
                                   self.plugin.path_overlay, self.show_labels, self.show_path)
        else:
            self.map_view.origin = None
            self.map_view.hits = []
            canvas.push()
            canvas.translate(0, banner)
            canvas.text_colour('@face_text')
            canvas.font(22, bold=True)
            canvas.text(24, 28, CHARTS[self.kind])
            canvas.font(14)
            canvas.text(24, 76, 'Loading propagation chart…' if self.kind in self.busy else 'No chart loaded. Use Refresh to try again.')
            error = self.errors.get(self.kind)
            if error:
                # Keep failures readable even when the host clips its status bar.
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
