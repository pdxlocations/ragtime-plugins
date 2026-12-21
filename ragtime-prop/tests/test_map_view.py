from pathlib import Path
import sys
import unittest
from dataclasses import replace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'integrations/ragtime'))
import test_plugin as fixtures
from ragtime_prop.charts import svg_map_bounds, render_svg
from ragtime_prop.app import TAB


class BoundsTests(unittest.TestCase):
    def test_kc2g_compact_relative_rectangle(self):
        svg = b'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1144.848 678.886">
          <clipPath id="map"><path d="M35.305 570.542v-546.4h1092.8v546.4z"/></clipPath>
          <clipPath id="legend"><path d="M120.981 655.77h921.447v-52.204H120.981z"/></clipPath>
        </svg>'''
        x, y, w, h = svg_map_bounds(svg)
        self.assertAlmostEqual(x, 35.305/1144.848)
        self.assertAlmostEqual(y, 24.142/678.886)
        self.assertAlmostEqual(w, 1092.8/1144.848)
        self.assertAlmostEqual(h, 546.4/678.886)

    def test_unknown_bounds_do_not_discard_renderable_chart(self):
        from types import SimpleNamespace
        renderer = SimpleNamespace(svg_to_bytes=lambda **_: fixtures.png())
        with patch.dict(sys.modules, {'resvg_py': renderer}):
            chart = render_svg(b'<svg xmlns="http://www.w3.org/2000/svg" width="2" height="1"/>')
        self.assertEqual(chart.png, fixtures.png())
        self.assertIsNone(chart.map_bounds)

    def test_rect_and_path_clip_bounds_skip_legend_and_page(self):
        for geometry in ['<rect x="30" y="20" width="1000" height="500"/>',
                         '<path d="M 30 20 L 1030 20 L 1030 520 L 30 520 z"/>']:
            svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1100 600">'
                   '<defs><clipPath id="map">'+geometry+'</clipPath>'
                   '<clipPath id="legend"><rect x="30" y="550" width="1000" height="10"/></clipPath>'
                   '</defs></svg>').encode()
            self.assertEqual(svg_map_bounds(svg), (30/1100, 20/600, 1000/1100, 500/600))

    def test_unrecognized_geography_is_rejected_instead_of_miscentered(self):
        for shape in ['<path d="M 0 0 C 30 20 1030 520 30 520 Z"/>',
                      '<rect width="1000" height="100"/>']:
            with self.assertRaises(ValueError):
                svg_map_bounds(('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1100 600">'
                                '<clipPath>'+shape+'</clipPath></svg>').encode())


class InteractionTests(unittest.TestCase):
    finish = fixtures.PluginTests.finish

    def setUp(self):
        fixtures.PluginTests.setUp(self)
        self.plugin._notification('station', {'call': 'K1PDX', 'locator': 'CN85pk'})
        self.fake.pump()
        self.finish()
        self.view = self.plugin.propagation.map_view
        self.paint()

    def paint(self, width=1000, height=700):
        return self.fake.paint(TAB, width=width, height=height)

    def event(self, what, x, y, **kwargs):
        self.fake.pointer(TAB, what, x, y, **kwargs)
        self.fake.pump()

    def test_banner_uses_measured_width_and_reflows_on_resize(self):
        segments = 'Segment MUFs (~3000 km each): S1 13.4 · S2 11.6 · S3 8.8 · S4 9.2 · S5 9.9 · S6 12.0 MHz'
        lowest = 'Lowest sampled segment: 8.8 MHz · Reference segments are not actual modeled hops.'
        self.plugin.propagation.path_lines = [
            'X7MHI → JK86dc · Path MUF 17.1 MHz · 20 Dec 23:00 UTC',
            segments, lowest, '11953 km · initial bearing 40°']
        pending = []

        def measure(texts, size, bold, on_result):
            pending.append((texts, size, bold, on_result))

        def banner(width):
            ops = self.fake.paint(TAB, width=width, height=700, scale=2)
            return [op[3] for op in ops if op[0] == 'text' and op[2] < self.view.viewport[1]]

        with patch.object(self.plugin, 'measure', side_effect=measure):
            banner(587)
            self.assertEqual([(size, bold) for _, size, bold, _ in pending], [(15, True), (12, False)])
            for texts, size, bold, reply in pending:
                reply([(len(t) * (6 if bold else 4.5), size) for t in texts])
            wide = banner(587)
            self.assertEqual(wide[:4], self.plugin.propagation.path_lines)
            self.assertEqual(len(wide), 5)
            self.assertEqual(self.view.viewport[1], 120)
            narrow = banner(310)
            self.assertGreater(len(narrow), len(wide))
            self.assertEqual(' '.join(narrow), ' '.join(wide))
            self.assertTrue(any('S6 12.0' in line for line in narrow))
            self.assertEqual(banner(587), wide)
            self.assertEqual(len(pending), 2)

    def test_initial_view_fills_viewport_and_centres_home(self):
        _, _, w, h = self.view.viewport
        ww, wh = self.view.world
        self.assertGreaterEqual(ww, w)
        self.assertGreaterEqual(wh, h)
        lat, lon = self.view.home
        self.assertAlmostEqual(self.view.u, (lon+180)/360)
        self.assertAlmostEqual(self.view.v, (90-lat)/180)
        self.assertTrue(any(op[:2] == ['textcolour', '#153568'] for op in self.paint()))

    def test_unknown_bounds_show_full_chart_and_disable_stale_map_geometry(self):
        tab = self.plugin.propagation
        tab.charts['muf'] = replace(tab.charts['muf'], map_bounds=None)
        images = [op for op in self.paint() if op[0] == 'image']
        self.assertEqual(len(images), 1)
        self.assertIsNone(self.view.viewport)
        self.assertIsNone(self.view.world)
        self.assertIn('Full chart shown', tab.status())
        tab.charts['muf'] = replace(tab.charts['muf'], map_bounds=(0, 0, 1, 1))
        self.paint()
        self.assertIsNotNone(self.view.world)

    def test_wheel_zoom_keeps_geographic_point_under_cursor(self):
        self.view.v = .5
        x, y = 700, 400
        vx, vy, w, h = self.view.viewport
        ww, wh = self.view.world
        before = (self.view.u+(x-vx-w/2)/ww, self.view.v+(y-vy-h/2)/wh)
        self.event('wheel', x, y, wheel=2)
        self.paint()
        ww, wh = self.view.world
        after = (self.view.u+(x-vx-w/2)/ww, self.view.v+(y-vy-h/2)/wh)
        self.assertAlmostEqual(before[0], after[0])
        self.assertAlmostEqual(before[1], after[1])

    def test_drag_moves_map_and_release_stops_dragging(self):
        old = self.view.u
        ww = self.view.world[0]
        self.event('down', 400, 350)
        self.event('move', 500, 350)
        self.assertAlmostEqual(self.view.u, (old-100/ww) % 1)
        self.event('up', 500, 350)
        current = self.view.u
        self.event('move', 600, 350)
        self.assertEqual(self.view.u, current)

    def test_banner_does_not_pan_or_zoom_map(self):
        old = self.view.u, self.view.v, self.view.zoom
        self.event('down', 400, 10)
        self.event('move', 500, 20)
        self.event('wheel', 500, 10, wheel=3)
        self.assertEqual((self.view.u, self.view.v, self.view.zoom), old)

    def test_dateline_wrap_draws_adjacent_tiles_without_blank_gap(self):
        self.view.u, self.view.v = .99, .5
        ops = self.paint()
        images = [op for op in ops if op[0] == 'image']
        self.assertEqual(len(images), 2)
        self.assertAlmostEqual(images[1][2]-images[0][2], self.view.world[0], delta=.02)
        self.event('down', 400, 350)
        self.event('move', 400-self.view.world[0]/4, 350)
        self.assertAlmostEqual(self.view.u, .24)

    def test_zoom_limits_and_vertical_pan_bounds(self):
        for wheel in [1000000, -1000000, -1000000, -1000000]:
            self.event('wheel', 500, 350, wheel=wheel)
            self.paint()
            self.assertLessEqual(self.view.zoom, 64)
            self.assertGreaterEqual(self.view.world[0], self.view.viewport[2])
        self.event('down', 400, 350)
        self.event('move', 400, -100000)
        self.assertTrue(0 <= self.view.v <= 1)

    def test_full_map_includes_legend_and_wheel_returns_to_zoomed_map(self):
        self.fake.control(TAB, 'full-map')
        self.fake.pump()
        images = [op for op in self.paint() if op[0] == 'image']
        self.assertEqual(len(images), 1)
        self.assertLessEqual(images[0][4], 1000)
        self.event('wheel', 500, 350, wheel=2)
        self.paint()
        self.assertFalse(self.view.overview)

    def test_refresh_resize_summary_and_chart_switch_preserve_user_view(self):
        self.event('wheel', 500, 350, wheel=2)
        self.event('down', 400, 350)
        self.event('move', 500, 350)
        self.event('up', 500, 350)
        old = self.view.u, self.view.v, self.view.zoom
        self.plugin.propagation.path_changed(['Long path summary', 'Second line'])
        self.paint(width=900, height=650)
        self.fake.control(TAB, 'chart', 'fof2')
        self.fake.pump()
        self.finish()
        self.paint(width=900, height=650)
        self.assertEqual((self.view.u, self.view.v, self.view.zoom), old)

    def test_home_button_and_station_change_recentre(self):
        self.view.u, self.view.v = .5, .5
        self.fake.control(TAB, 'home')
        self.fake.pump()
        self.paint()
        lat, lon = self.view.home
        self.assertAlmostEqual(self.view.u, (lon+180)/360)
        self.assertAlmostEqual(self.view.v, (90-lat)/180)
        self.plugin._notification('station', {'locator': 'JO22ab'})
        self.fake.pump()
        self.paint()
        self.assertGreater(self.view.u, .5)

    def test_polar_home_remains_centred_and_covers_map(self):
        self.plugin._notification('station', {'locator': 'AR08aa'})
        self.fake.pump()
        self.paint()
        lat, lon = self.view.home
        self.assertAlmostEqual(self.view.v, (90-lat)/180)
        self.assertGreaterEqual(self.view.world[1], self.view.viewport[3])
