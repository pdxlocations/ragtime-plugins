import unittest
from datetime import datetime, timezone
from unittest.mock import patch

import test_path_muf as fixtures
from ragtime_prop.app import TAB
from ragtime_prop.forecast import state, windows
from ragtime_prop.outlook import parse_outlook
from ragtime_prop.kc2g import Prediction, Cell, PathForecast, BANDS
from ragtime_prop.forecast import lowest_band


def sample(i, bcr=95, pop=99):
    return Prediction(100000 + 3600 * i, {f: Cell(bcr, pop, -135) for f in BANDS.values()})


class ForecastTests(unittest.TestCase):
    click = fixtures.PathTests.click
    finish = fixtures.PathTests.finish
    clear = fixtures.PathTests.clear

    def setUp(self):
        fixtures.PathTests.setUp(self)
        self.tab = self.plugin.propagation
        self.rows = [sample(i) for i in range(25)]

        def fetch(*_):
            hours = tuple(h for h in self.rows if h.timestamp >= self.now)
            if not hours:
                raise ValueError('No samples')
            return PathForecast(hours[0].timestamp, hours)

        self.overlay.fetch = fetch

    def control(self, name, value=None):
        self.fake.control(TAB, name, value)
        self.fake.pump()

    def show(self):
        self.click()
        self.finish()
        self.control('chart', 'forecast')

    def test_muf_graph_follows_hour_without_changing_bcr(self):
        self.rows = [
            Prediction(h.timestamp, h.cells, dict(opmuf=15 + i, muf10=14 + i, muf50=12 + i, muf90=9 + i))
            for i, h in enumerate(self.rows)
        ]
        self.show()
        self.assertIn('OPMUF 15.0 MHz', str(self.tab.path_lines))
        self.control('hour', 24)
        self.assertIn('OPMUF 39.0 MHz', str(self.fake.paint(TAB)))
        self.control('forecast-tools', 'muf-graph')
        for w, h in [(330, 310), (587, 454)]:
            ops = str(self.fake.paint(TAB, width=w, height=h))
            for text in ('MUF10 38.0', 'MUF50 36.0', 'MUF90 33.0', 'OPMUF 39.0', 'BCR 95.0%'):
                self.assertIn(text, ops)
        self.control('forecast-tools', 'muf-graph')
        self.assertNotIn('MUF50', str(self.fake.paint(TAB)))
        self.assertFalse(self.jobs)

    def test_grid_selects_hour_and_band_without_extra_fetch(self):
        self.rows[5] = sample(5, 31, 10)
        self.show()
        for w, h in [(330, 310), (587, 454), (1000, 650)]:
            ops = self.fake.paint(TAB, width=w, height=h)
            self.assertIn('BCR 95.0%', str(ops))
            self.assertIn('MUF prob. 99.0%', str(ops))
            self.assertFalse(any(op[0] == 'image' for op in ops))
        left, top, step, row = self.tab.forecast_grid
        self.fake.pointer(TAB, 'down', left + 5.5 * step, top + row / 2, button='left')
        self.fake.pump()
        self.assertEqual(self.tab.band, '10m')
        self.assertIn('BCR 31.0%', str(self.fake.paint(TAB)))
        self.assertEqual(self.jobs, [])
        self.control('forecast-tools', 'windows')
        self.assertIn('Longest', self.fake.asks[-1].text)
        self.control('refresh')
        self.assertEqual(len(self.jobs), 1)
        self.finish()
        self.assertEqual(self.fake.sent, [])

    def test_weak_forecast_shows_variation_without_qualifying(self):
        self.rows = [sample(i, bcr) for i, bcr in enumerate((14.8, 0, 29, 49))]
        self.show()
        ops = self.fake.paint(TAB, width=984, height=536)
        left, top, step, row = self.tab.forecast_grid
        fills, labels = [], []
        for op in ops:
            if op[0] == 'brush':
                fill = op[1]
            if op[0] == 'rect' and abs(op[2] - (top + 4 * row + 1)) < 0.1:
                fills.append(fill)
            if op[0] == 'text' and abs(op[2] - (top + 4.5 * row)) < 0.1 and op[1] > left:
                labels.append(op[3])
        self.assertEqual(len(set(fills[:5])), 5)
        self.assertEqual(labels[:5], ['15%', '0%', '29%', '49%', '·'])
        self.assertIn('BCR 14.8%', str(ops))
        self.assertFalse(windows(self.rows, 14.175))

    def test_missing_and_below_threshold_samples_do_not_bridge_gaps(self):
        hours = [sample(0), Prediction(103600, {}), sample(3), sample(4)]
        self.assertEqual(state(hours[1], 14.175), 'unknown')
        self.assertEqual(state(sample(0, 51), 14.175), 'edge')
        self.assertEqual(state(sample(0, 50), 14.175), 'outside')
        self.assertEqual(state(hours[0], 14.175), 'inside')
        self.assertEqual(windows(hours, 14.175), [[110800, 114400], [100000]])

    def test_lowest_qualifying_band_depends_on_selected_threshold(self):
        self.rows[0] = Prediction(
            100000, {1.9: Cell(50, 100, -125), 5.33: Cell(65, 80, -120), 14.175: Cell(88, 90, -110)}
        )
        self.assertEqual(lowest_band(self.rows[0], 50), '60m')
        self.assertEqual(lowest_band(self.rows[0], 88), '—')
        self.show()
        self.control('forecast-tools', 'threshold')
        self.fake.answer_ask({'percent': '70'})
        self.fake.pump()
        self.assertIn('Lowest qualifying band · 20m (BCR >70%)', str(self.fake.paint(TAB)))
        self.assertFalse(self.jobs)

    def test_power_change_ignores_pending_old_result(self):
        self.click()
        self.control('chart', 'forecast')
        with patch('ragtime_prop.path_muf.fetch_path') as fetch:
            fetch.return_value = PathForecast(self.now, (sample(0, 31),))
            self.control('forecast-tools', 'power')
            self.fake.answer_ask({'watts': '5'})
            self.fake.pump()
            self.finish()
            self.assertIsNone(self.overlay.result)
            self.finish()
            fetch.assert_called_once_with('CN85pm', 'FN31pr', power=5)
            self.assertIn('BCR 31.0%', str(self.fake.paint(TAB)))
            self.assertFalse(self.fake.sent)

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
