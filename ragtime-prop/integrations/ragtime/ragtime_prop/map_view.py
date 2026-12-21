"""Pan/zoom a rectangular geographic chart through the existing canvas API."""
import math
from ragtime_plugin import globus


class MapView:
    def __init__(self):
        self.u, self.v, self.zoom = .5, .5, 2.0
        self.overview = False
        self.drag = None
        self.viewport = None
        self.world = None
        self.home = None
        self.origin = None
        self.hits = []

    def centre_home(self, locator):
        from .path_muf import centre
        locator = globus.tidy_locator(locator)
        self.home = centre(locator) if locator else None
        lat, lon = self.home or (0, 0)
        self.u, self.v = (lon + 180) / 360, (90 - lat) / 180
        self.zoom, self.overview, self.drag = 2.0, False, None
        self.home_pending = True

    def constrain(self):
        self.u %= 1
        if self.viewport and self.world:
            half = self.viewport[3] / (2 * self.world[1])
            self.v = min(max(self.v, half), 1-half) if half < .5 else .5

    def paint(self, canvas, chart, image, viewport, call='Home', layer=None):
        self.origin = None
        self.hits = []
        self.viewport = viewport
        x, y, width, height = viewport
        if chart.map_bounds is None:
            # A valid chart must remain visible even if its producer changes
            # SVG geometry. Avoid pretending unknown margins are geographic.
            self.viewport = self.world = self.drag = None
            scale = min(width / chart.width, height / chart.height)
            canvas.image(image, x+(width-chart.width*scale)/2,
                         y+(height-chart.height*scale)/2, chart.width*scale, chart.height*scale)
            return
        left, top, fraction_w, fraction_h = chart.map_bounds
        pw, ph = chart.width * fraction_w, chart.height * fraction_h
        base = max(width / pw, height / ph)
        canvas.push()
        canvas.clip(x, y, width, height)
        if self.overview:
            scale = min(width / chart.width, height / chart.height)
            canvas.image(image, x+(width-chart.width*scale)/2,
                         y+(height-chart.height*scale)/2, chart.width*scale, chart.height*scale)
            self.origin = (x+(width-chart.width*scale)/2+left*chart.width*scale,
                           y+(height-chart.height*scale)/2+top*chart.height*scale)
            self.world = pw*scale, ph*scale
            if layer:
                canvas.image(layer, *self.origin, *self.world)
            self.u = (chart.width/2-left*chart.width)/pw
            self.v = (chart.height/2-top*chart.height)/ph
            self.zoom = scale/base
        else:
            if getattr(self, 'home_pending', False):
                # Keep a near-polar home centered without showing past the poles.
                margin = max(1/128, min(self.v, 1-self.v))
                self.zoom = min(64, max(2, height/(2*ph*base*margin)))
                self.home_pending = False
            self.zoom = min(64, max(width / (pw*base), self.zoom))
            scale = base * self.zoom
            ww, wh = pw * scale, ph * scale
            self.world = ww, wh
            self.constrain()
            ox, oy = x+width/2-self.u*ww, y+height/2-self.v*wh
            self.origin = ox, oy
            first = math.floor((x-ox)/ww)
            last = math.ceil((x+width-ox)/ww)
            for tile in range(first, last):
                tx = ox + tile*ww
                canvas.push()
                # Crop away the title, axis labels and colour legend while
                # zoomed; adjacent copies meet at the actual dateline.
                canvas.clip(tx, oy, ww, wh)
                canvas.image(image, tx-left*chart.width*scale,
                             oy-top*chart.height*scale, chart.width*scale, chart.height*scale)
                if layer:
                    canvas.image(layer, tx, oy, ww, wh)
                canvas.pop()
            if self.home:
                lat, lon = self.home
                hu, hv = (lon+180)/360, (90-lat)/180
                hx = x+width/2+((hu-self.u+.5) % 1-.5)*ww
                hy = y+height/2+(hv-self.v)*wh
                canvas.pen('#ffffff', 2)
                canvas.brush('#153568')
                canvas.circle(hx, hy, 5)
                canvas.font(13, bold=True)
                label = (call or 'Home')[:32]
                label_width = len(label)*9+12
                lx = min(max(x, hx+10), max(x, x+width-label_width))
                canvas.pen(None)
                canvas.brush('#ffffff')
                canvas.rect(lx, hy-10, label_width, 22, 3)
                canvas.text_colour('#153568')
                canvas.text(lx+6, hy-7, label)
        canvas.pop()

    def positions(self, lat, lon):
        if not self.origin or not self.world:
            return []
        x, y, w, h = self.viewport
        ox, oy = self.origin
        ww, wh = self.world
        px, py = ox+(lon+180)/360*ww, oy+(90-lat)/180*wh
        tiles = [0] if self.overview else range(math.floor((x-px)/ww), math.ceil((x+w-px)/ww)+1)
        return [(px+t*ww, py) for t in tiles if x <= px+t*ww <= x+w and y <= py <= y+h]

    def location(self, x, y):
        if not self.origin or not self.world:
            return None
        vx, vy, w, h = self.viewport
        ox, oy = self.origin
        ww, wh = self.world
        u, v = (x-ox)/ww, (y-oy)/wh
        if not (vx <= x < vx+w and vy <= y < vy+h and 0 <= v <= 1):
            return None
        if self.overview and not 0 <= u <= 1:
            return None
        return 90-v*180, (u % 1)*360-180

    def overlays(self, canvas, stations, overlay, labels=True, show_path=True):
        if not self.origin:
            return
        from .path_muf import centre
        from .profile import route_geometry, along_route
        x, y, w, h = self.viewport
        canvas.push()
        canvas.clip(x, y, w, h)
        if self.overview:
            canvas.clip(*self.origin, *self.world)
        self.hits = []
        if show_path and overlay.remote and globus.tidy_locator(overlay.plugin.locator):
            geometry = route_geometry(overlay.plugin.locator, overlay.remote)
            points = [along_route(geometry, geometry[3]*i/180) for i in range(181)]
            # Unwrap each small segment, then repeat across the dateline.
            canvas.pen('#5bc9ff', 2)
            for a, b in zip(points, points[1:]):
                lon = a[1]+((b[1]-a[1]+180) % 360-180)
                ox, oy = self.origin
                ww, wh = self.world
                ax, ay = ox+(a[1]+180)/360*ww, oy+(90-a[0])/180*wh
                bx, by = ox+(lon+180)/360*ww, oy+(90-b[0])/180*wh
                tiles = [-1, 0, 1] if self.overview else range(math.floor((x-max(ax,bx))/ww), math.ceil((x+w-min(ax,bx))/ww)+1)
                for tile in tiles:
                    canvas.line(ax+tile*ww, ay, bx+tile*ww, by)
            available = [s for s in overlay.profile.segments if s.mhz is not None] if overlay.profile else []
            low = min(available, key=lambda s: s.mhz) if available else None
            if not overlay.profile or not overlay.profile.segments:
                label = ('Path MUF %.1f MHz' % overlay.result.mhz if overlay.result else
                         'MUF unavailable' if overlay.path_error else 'MUF loading…')
                for px, py in self.positions(*along_route(geometry, geometry[3]/2)):
                    self.marker(canvas, px, py, label, '#5bc9ff')
            for i, segment in enumerate(overlay.profile.segments if overlay.profile else (), 1):
                for px, py in self.positions(*segment.at):
                    self.marker(canvas, px, py, 'S%d %s%s' % (i, '%.1f' % segment.mhz if segment.mhz is not None else '—', ' LOW' if segment is low else ''), '#ffb347' if segment is low else '#5bc9ff')
            for px, py in self.positions(*centre(overlay.remote)):
                self.marker(canvas, px, py, overlay.call, '#5bc9ff')
        for station in stations:
            for px, py in self.positions(*centre(station['locator'])):
                self.marker(canvas, px, py, station['call'] if labels else '', station['colour'])
                self.hits.append((px, py, station))
        canvas.pop()

    @staticmethod
    def marker(canvas, x, y, label, colour):
        canvas.pen('#122238', 2)
        canvas.brush(colour)
        canvas.circle(x, y, 5)
        if label:
            canvas.pen(None)
            canvas.brush('#ffffff')
            canvas.rect(x+8, y-11, len(label)*9+12, 22, 3)
            canvas.text_colour('#153568')
            canvas.font(13, bold=True)
            canvas.text(x+14, y-8, label)

    def zoom_at(self, factor, x=None, y=None):
        if not self.viewport or not self.world:
            return False
        vx, vy, width, height = self.viewport
        x, y = (vx+width/2 if x is None else x), (vy+height/2 if y is None else y)
        ww, wh = self.world
        anchor_u = self.u + (x-vx-width/2)/ww
        anchor_v = self.v + (y-vy-height/2)/wh
        minimum = width / ww * self.zoom
        zoom = min(64, max(minimum, self.zoom*factor))
        ratio = zoom / self.zoom
        self.u = anchor_u - (x-vx-width/2)/(ww*ratio)
        self.v = anchor_v - (y-vy-height/2)/(wh*ratio)
        self.zoom, self.world = zoom, (ww*ratio, wh*ratio)
        self.overview = False
        self.home_pending = False
        self.constrain()
        self.drag = None
        return True

    def pointer(self, event):
        if event.what in ('up', 'leave'):
            self.drag = None
            return False
        if not self.viewport:
            return False
        x, y, width, height = self.viewport
        inside = x <= event.x < x+width and y <= event.y < y+height
        if event.what == 'wheel' and inside:
            return self.zoom_at(1.25 ** max(-8, min(8, event.wheel)), event.x, event.y)
        if event.what == 'down' and event.button == 'left' and inside:
            self.drag = event.x, event.y, self.u, self.v
        elif event.what == 'move' and self.drag and self.world:
            self.overview = False
            self.home_pending = False
            sx, sy, u, v = self.drag
            self.u = u-(event.x-sx)/self.world[0]
            self.v = v-(event.y-sy)/self.world[1]
            self.constrain()
            return True
        return False
