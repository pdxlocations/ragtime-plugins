"""Pan/zoom a rectangular geographic chart through the existing canvas API."""
import math
from ragtime_plugin import globus
from .kc2g import display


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

    def paint(self, canvas, chart, image, viewport, call='Home', layer=None, show_mhz=True):
        self.origin = None
        self.hits = []
        self.viewport = viewport
        self.occupied = []
        self.sample = chart.mhz_at if show_mhz else None
        self.fof2_map = image in ('prop-fof2', 'prop-classic-fof2')
        self.muf_map = self.fof2_map or image in ('prop-muf', 'prop-opmuf')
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
        if self.home and not self.overview:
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
            self.occupied.append((min(hx-5, lx), hy-10, max(hx+5, lx+label_width), hy+12))
            canvas.rect(lx, hy-10, label_width, 22, 3)
            canvas.text_colour('#153568')
            canvas.text(lx+6, hy-7, label)
        canvas.pop()

    def frequency_labels(self, canvas, sample):
        # Anchor readings to geography so they move with the map while panning.
        x, y, w, h = self.viewport
        ox, oy = self.origin
        ww, wh = self.world
        cols = max(1, int(ww / max(175, w / 4)))
        rows = max(1, int(wh / max(120, h / 3)))
        dx, dy = ww / cols, wh / rows
        left = ox + dx / 2
        top = oy + dy / 2
        canvas.pen(None)
        canvas.brush('#102238bb')
        canvas.text_colour('#ffffff')
        canvas.font(12, bold=True)
        for j in range(math.ceil((y+10-top)/dy), math.ceil((y+h-10-top)/dy)):
            py = top + j * dy
            for i in range(math.ceil((x+20-left)/dx), math.ceil((x+w-20-left)/dx)):
                px = left + i * dx
                # Allow for the 36 x 18 chip and a gap around the route and labels.
                if any(left_edge-26 <= px <= r+26 and t-17 <= py <= b+17
                       for left_edge, t, r, b in self.occupied):
                    continue
                point = self.location(px, py)
                value = sample(*point) if point else None
                if value is not None:
                    canvas.rect(px-18, py-9, 36, 18, 4)
                    canvas.text(px, py, f'{value:.1f}', 'c')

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
                    x1, x2 = ax+tile*ww, bx+tile*ww
                    canvas.line(x1, ay, x2, by)
                    if self.sample:
                        self.occupied.append((min(x1,x2), min(ay,by), max(x1,x2), max(ay,by)))
            values, low = overlay.segment_values()
            if not values:
                if self.fof2_map:
                    sample = overlay.result.forecast[0] if overlay.result else None
                    label = f'OPMUF {sample.mhz()} MHz' if sample and 'opmuf' in sample.muf else 'OPMUF —'
                else:
                    label = overlay.path_label()
                for px, py in self.positions(*along_route(geometry, geometry[3]/2)):
                    self.marker(canvas, px, py, label, '#5bc9ff')
            for i, segment in enumerate(overlay.profile.segments if overlay.profile else (), 1):
                for px, py in self.positions(*segment.at):
                    label = f'S{i} {display(values[i-1])}' + (' LOW' if i-1 == low else '')
                    if self.muf_map:
                        ts = overlay.result.timestamp if overlay.result else segment.timestamp
                        sample = next((s for s in segment.forecast if s.timestamp == ts), None)
                        if sample and 'opmuf' in sample.muf:
                            label = f'S{i} OP {sample.mhz()} MHz'
                        elif self.fof2_map:
                            label = f'S{i} OP —'
                    self.marker(canvas, px, py, label, '#ffb347' if i-1 == low else '#5bc9ff')
            for px, py in self.positions(*centre(overlay.remote)):
                self.marker(canvas, px, py, overlay.call, '#5bc9ff')
        for station in stations:
            for px, py in self.positions(*centre(station['locator'])):
                self.marker(canvas, px, py, station['call'] if labels else '', station['colour'])
                self.hits.append((px, py, station))
        if self.sample:
            self.frequency_labels(canvas, self.sample)
        canvas.pop()

    def marker(self, canvas, x, y, label, colour):
        canvas.pen('#122238', 2)
        canvas.brush(colour)
        canvas.circle(x, y, 5)
        self.occupied.append((x-5, y-5, x+5, y+5))
        if label:
            canvas.pen(None)
            canvas.brush('#ffffff')
            left, top, w, h = self.viewport
            width = len(label)*9+12
            lx = x+8 if x+8+width <= left+w else max(left, x-8-width)
            ly = max(top, min(y-11, top+h-22))
            self.occupied.append((lx, ly, lx+width, ly+22))
            canvas.rect(lx, ly, width, 22, 3)
            canvas.text_colour('#153568')
            canvas.font(13, bold=True)
            canvas.text(lx+6, ly+3, label)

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
