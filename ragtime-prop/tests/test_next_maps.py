import io
import json
import struct
import unittest
from unittest.mock import patch

import test_plugin as fixtures
from ragtime_prop import next_maps as maps
from ragtime_prop.app import TAB
from ragtime_prop.charts import Chart


class GridTests(unittest.TestCase):
    def test_frames_have_explicit_hour_and_metric_order(self):
        def block(body):
            return struct.pack('<I', len(body)) + body

        head = dict(
            res=2,
            lat0=-90,
            lng0=-180,
            nlat=91,
            nlng=181,
            missing=-32768,
            metrics=[dict(name='mufd', scale=0.01), dict(name='fof2', scale=0.01)],
            hours=[91000, 94600],
            run_info=dict(run_id=42),
        )

        def frame(index):
            n = 91 * 181
            return block(
                struct.pack('<I', index)
                + struct.pack('<h', 2300 + index) * n
                + struct.pack('<h', 400 + index) * n
            )

        stream = block(json.dumps(head).encode()) + frame(1) + frame(0)
        header, frames = maps.decode(io.BytesIO(stream), (42, 91000))
        values, scale = maps.metric(header, frames[1], 'fof2')
        self.assertEqual(len(values), 91 * 181)
        self.assertAlmostEqual(values[0] * scale, 4.01)
        for bad in (
            stream[:-1],
            block(json.dumps(head).encode()) + frame(0) * 2,
            struct.pack('<I', 2**31),
        ):
            with self.assertRaises(ValueError):
                maps.decode(io.BytesIO(bad), (42, 91000))
        with self.assertRaises(ValueError):
            maps.decode(io.BytesIO(stream), (41, 91000))

    def test_north_is_up_and_missing_values_do_not_get_a_color(self):
        head = dict(nlat=3, nlng=2, missing=-32768, metrics=[dict(name='mufd', scale=0.01)])
        frame = struct.pack('<I6h', 0, -32768, 100, 200, 200, 4200, 4200)
        with (
            patch.object(maps, 'WIDTH', 2),
            patch.object(maps, 'HEIGHT', 2),
            patch.object(maps, 'png', lambda w, h, rows: list(rows)),
        ):
            north, south = maps.raster(head, frame, 'muf')
        self.assertEqual(north.hex(), (maps.SPECTRUM[7] + 'ff') * 2)
        self.assertEqual(south.hex(), '192940ff' * 2)

    def test_frequency_readings_follow_geography_and_skip_missing_cells(self):
        head = dict(nlat=3, nlng=3, missing=-32768, metrics=[dict(name='mufd', scale=0.01)])
        frame = struct.pack('<I9h', 0, -32768, 100, -32768, 200, 400, 200, 4200, 4400, 4200)
        sample = maps.frequency_sampler(head, frame, 'muf')
        self.assertAlmostEqual(sample(45, -90), 23)
        self.assertAlmostEqual(sample(45, 270), 23)
        self.assertAlmostEqual(sample(90, 0), 44)
        self.assertIsNone(sample(-45, 90))
        self.assertIsNone(maps.frequency_sampler(head, frame, 'band'))

    def test_all_legends_match_their_palettes(self):
        for key in maps.TITLES:
            colors, labels = maps.scale(key)
            self.assertEqual(len(colors), 10)
            self.assertEqual(len(labels), len(colors))
        self.assertEqual(maps.scale('band')[1][0], '160m')
        self.assertEqual(maps.scale('bcr')[1][-1], '90%')


class MapControls(unittest.TestCase):
    setUp = fixtures.PluginTests.setUp
    finish = fixtures.PluginTests.finish

    def control(self, name, value):
        self.fake.control(TAB, name, value)
        self.fake.pump()

    def test_mhz_labels_on_zoomed_and_full_map(self):
        self.finish()
        tab = self.plugin.propagation
        tab.charts['muf'] = Chart(fixtures.png(), 2, 1, 'UTC', legend=maps.scale('muf'),
                                  mhz_at=lambda lat, lon: 23.45 + lat / 10)
        for overview in (False, True):
            tab.map_view.overview = overview
            ops = self.fake.paint(TAB, width=587, height=454)
            self.assertIn('MUF (3000 km) · MHz', str(ops))
            labels = [op for op in ops if op[0] == 'text' and op[3].replace('.', '').isdigit()]
            self.assertGreater(len(labels), 0)
            self.assertLessEqual(len(labels), 12)
            for _, x, y, label, *_ in labels:
                lat, lon = tab.map_view.location(x, y)
                self.assertAlmostEqual(float(label), 23.45 + lat / 10, delta=0.09)
        self.control('layers', 'mhz')
        ops = self.fake.paint(TAB, width=587, height=454)
        self.assertFalse(any(op[0] == 'text' and op[3].replace('.', '').isdigit() for op in ops))

    def test_scrubbing_drops_old_hour_and_renders_latest(self):
        tab = self.plugin.propagation
        self.control('map-hour', 3)
        self.control('map-hour', 24)
        self.assertEqual(len(self.jobs), 1)
        self.finish()
        self.assertNotIn('prop-muf', self.fake.images)
        self.assertEqual(len(self.jobs), 1)
        self.finish()
        self.assertEqual(tab.map_settings['muf'][0], 24)
        self.assertIn('prop-muf', self.fake.images)

    def test_map_selector_classic_and_station_maps(self):
        self.finish()
        self.plugin._notification('station', {'locator': 'CN85pk'})
        self.fake.pump()
        tab = self.plugin.propagation
        tab.fetch = None
        chart = Chart(fixtures.png(), 2, 1, '21 Dec 20:00 UTC', legend=maps.scale('bcr'))
        with patch.object(maps, 'fetch', return_value=chart) as fetch:
            self.control('maps', 'bcr')
            self.finish()
            fetch.assert_called_once_with('bcr', 0, 'CN85pk', '20m', 100)
            self.control('band', '40m')
            self.finish()
            fetch.assert_called_with('bcr', 0, 'CN85pk', '40m', 100)
            ops = self.fake.paint(TAB, width=587, height=454)
            self.assertIn('Reliability · 40m', str(ops))
            self.assertIn('90%', str(ops))
            self.assertFalse(tab.map_view.location(100, 440))
        with patch('ragtime_prop.app.fetch_chart', return_value=chart) as classic:
            self.control('maps', 'classic-fof2')
            self.finish()
            classic.assert_called_once_with('fof2')
        self.assertFalse(self.fake.sent)
