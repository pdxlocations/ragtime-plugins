"""Native Ragtime propagation tab. All state and SDK calls use the event thread."""
import threading
import webbrowser
from ragtime_plugin import Plugin, ui
from .charts import CHARTS, BASE, fetch_chart
from .map_view import MapView

TAB = 'propagation'
APP = 0xF102  # Experimental/local app ID; no over-the-air protocol.
VERSION = '0.1.7'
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
        self.map_view.centre_home(self.plugin.locator)
        if self.plugin.has_tabs:
            self.show()
            self.plugin.after(INTERVAL, self.tick)
        else:
            self.plugin.log('Ragtime Prop requires a Ragtime version with native plugin tabs.')

    def toolbar(self):
        return [ui.choice('chart', [ui.option(k, title) for k, (title, _) in CHARTS.items()], value=self.kind),
                ui.button('refresh', 'Refresh', enabled=self.kind not in self.busy),
                ui.check('auto', 'Auto refresh · 15 min', self.auto),
                ui.button('zoom-in', '+'), ui.button('zoom-out', '−'),
                ui.button('home', 'Home'), ui.button('full-map', 'Full map'),
                ui.stretch(), ui.button('source', 'Open KC2G')]

    def bottom(self):
        return [ui.label('Path MUF: click a point in Globus; Shift-click to clear. Right-click for path options.'),
                ui.label('Map: wheel to zoom · drag to pan · Home centers your station · Full map shows the legend.'),
                ui.label('Charts: KC2G · supported by WWROF · ionosonde data via GIRO / INGV'),
                ui.label('MUF: 3000 km paths. foF2: vertical incidence / NVIS. Frequencies in MHz.')]

    def station_changed(self, *_):
        self.map_view.centre_home(self.plugin.locator)
        self.update()

    def pointer(self, event):
        if event.tab != TAB:
            return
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
                                 status=self.status(), canvas=ui.canvas(background='@face'))
        if (reopening or self.kind not in self.charts) and self.kind not in self.busy:
            self.refresh()

    def update(self):
        if self.opened:
            self.plugin.update_tab(TAB, toolbar=self.toolbar(), status=self.status())
            self.plugin.refresh(TAB, 'main')

    def path_changed(self, lines):
        self.path_lines = lines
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
        if self.auto and self.opened:
            self.refresh()
        self.plugin.after(INTERVAL, self.tick)

    def control(self, tab, control, value, what):
        if tab != TAB:
            return
        if control == 'chart' and value in CHARTS:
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
        lines = [part for line in self.path_lines for part in
                 textwrap.wrap(line, max(12, int((canvas.width - 32) / 9)))]
        banner = 24 + 24 * len(lines)
        canvas.pen('#122238')
        canvas.brush('#122238')
        canvas.rect(0, 0, canvas.width, banner)
        canvas.text_colour('#ffffff')
        canvas.font(15, bold=True)
        for index, line in enumerate(lines):
            canvas.text(16, 12 + index * 24, line)
        available_height = max(1, canvas.height - banner)
        chart = self.charts.get(self.kind)
        if chart and self.kind in self.uploaded:
            self.map_view.paint(canvas, chart, 'prop-' + self.kind,
                                (0, banner, canvas.width, available_height), self.plugin.call)
        else:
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
