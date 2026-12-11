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

    def paint(self, canvas, chart, image, viewport, call='Home'):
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
            self.world = pw*scale, ph*scale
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
