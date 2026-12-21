import unittest
from datetime import datetime, timezone
from unittest.mock import patch

import test_path_muf as fixtures
from ragtime_prop.app import TAB
from ragtime_prop.forecast import state, windows
from ragtime_prop.outlook import parse_outlook
from ragtime_prop.path_muf import parse_prediction


def sample(i, muf=20, luf=5):
    return {'ts': 100000 + 3600 * i, 'metrics': {'muf_sp': muf, 'luf_sp': luf}}


class ForecastTests(unittest.TestCase):
    click = fixtures.PathTests.click
    finish = fixtures.PathTests.finish
    clear = fixtures.PathTests.clear

    def setUp(self):
        fixtures.PathTests.setUp(self)
        self.tab = self.plugin.propagation
        self.rows = [sample(i) for i in range(25)]
        self.overlay.fetch = lambda *_: parse_prediction(self.rows, self.now)

    def control(self, name, value=None):
        self.fake.control(TAB, name, value)
        self.fake.pump()

    def show(self):
        self.click()
        self.finish()
        self.control('chart', 'forecast')

    def test_grid_selects_hour_and_band_without_extra_fetch(self):
        self.rows[5] = sample(5, 31, 10)
        self.show()
        for w, h in [(330, 310), (587, 454), (1000, 650)]:
            ops = self.fake.paint(TAB, width=w, height=h)
            self.assertIn('MUF 20.0', str(ops))
            self.assertIn('LUF 5.0', str(ops))
            self.assertFalse(any(op[0] == 'image' for op in ops))
        left, top, step, row = self.tab.forecast_grid
        self.fake.pointer(TAB, 'down', left + 5.5 * step, top + row / 2, button='left')
        self.fake.pump()
        self.assertEqual(self.tab.band, '10m')
        self.assertIn('MUF 31.0', str(self.fake.paint(TAB)))
        self.assertEqual(self.jobs, [])
        self.control('forecast-tools', 'windows')
        self.assertIn('Longest', self.fake.asks[-1].text)
        self.control('refresh')
        self.assertEqual(len(self.jobs), 1)
        self.finish()
        self.assertEqual(self.fake.sent, [])

    def test_missing_and_unsorted_samples_do_not_bridge_gaps(self):
        data = [sample(4), sample(1, luf=None), sample(0), sample(3), sample(26)]
        hours = parse_prediction(data, self.now).forecast
        self.assertEqual(len(hours), 4)
        self.assertEqual(state(hours[1], 14), 'unknown')
        self.assertEqual(state(hours[0], 19), 'edge')
        self.assertEqual(state(hours[0], 4), 'outside')
        self.assertEqual(state(hours[0], 14), 'inside')
        self.assertEqual(windows(hours, 14), [[110800, 114400], [100000]])

    def test_alert_only_on_transition_and_disarms_on_path_change(self):
        self.rows[0] = sample(0, 12)
        self.show()
        self.control('alert', True)
        self.assertFalse(self.fake.asks)
        self.now += 3600
        self.overlay.tick()
        self.finish()
        self.assertEqual(len(self.fake.asks), 1)
        self.assertIn('20m predicted', self.fake.asks[0].text)
        self.control('refresh')
        self.finish()
        self.assertEqual(len(self.fake.asks), 1)
        self.click('OTHER', 'CN87aa')
        self.assertFalse(self.tab.alert)
        self.clear()
        self.finish()
        self.assertIn('Select a path', str(self.fake.paint(TAB)))
        self.assertEqual(len(self.fake.asks), 1)

    def test_stale_and_failed_forecasts_are_hidden(self):
        self.show()
        self.now += 3601
        self.assertIn('Forecast unavailable', str(self.fake.paint(TAB)))
        self.rows = []
        self.control('refresh')
        self.finish()
        self.assertIn('Forecast unavailable', str(self.fake.paint(TAB)))
        self.assertIsNone(self.tab.forecast_grid)
        self.control('chart', 'muf')
        self.assertNotIn('Forecast unavailable', str(self.fake.paint(TAB)))

    def test_outlook_independent_of_station(self):
        self.control('chart', 'forecast')
        self.assertIn('Select a path', str(self.fake.paint(TAB)))
        with patch('ragtime_prop.outlook.fetch_outlook', return_value='Space weather'):
            self.control('forecast-tools', 'outlook')
            self.finish()
        self.assertEqual(self.fake.asks[-1].text, 'Space weather')

    def test_noaa_storm_markers_and_staleness(self):
        text = ':Issued: 2026 Dec 21 1230 UTC\n' + ''.join(
            f'{i:02}-{(i + 3) % 24:02}UT  4.67 (G1)  2.00  1.33\n' for i in range(0, 24, 3)
        )
        text += 'R1-R2    5%    10%    15%\nR3 or greater    1%   2%   3%\n'
        now = datetime(2026, 12, 21, 13, tzinfo=timezone.utc)
        result = parse_outlook(text, now)
        self.assertIn('21 Dec    Kp 4.67', result)
        self.assertIn('R1–R2 15%    R3+ 3%', result)
        with self.assertRaises(ValueError):
            parse_outlook(text, now.replace(day=23))
        with self.assertRaises(ValueError):
            parse_outlook(text.split('R1-R2')[0], now)
