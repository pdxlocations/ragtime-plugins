import json
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'integrations/ragtime'))
import test_forecast as fixtures
from ragtime_prop import feeds
from ragtime_prop.app import TAB
from ragtime_prop.charts import png_size
from ragtime_prop.kc2g import Prediction, Cell, PathForecast
from ragtime_prop.planning import (
    Records,
    bottleneck,
    elevation,
    greyline,
    transition,
    trend,
)
from ragtime_prop.profile import Profile, Segment


class PlanningTests(unittest.TestCase):
    def test_records_survive_reopen_and_can_pause(self):
        with tempfile.TemporaryDirectory() as directory:
            r = Records(directory)
            r.save('TEST', 'CN85')
            ts = int(time.time())
            result = PathForecast(ts, (Prediction(ts, fixtures.sample(0).cells),))
            r.remember('FN31', 'CN85', result)
            r.remember('FN31', 'CN85', result)
            self.assertFalse(r.history('FN31', 'CN85', ts, 14.175, 5))
            r.toggle()
            r.close()
            r = Records(directory)
            self.assertFalse(r.enabled)
            self.assertEqual(r.favorites, {'TEST': 'CN85'})
            self.assertEqual(r.history('FN31', 'CN85', ts, 14.175), [(ts, 95.0, 99.0)])
            r.remember('FN31', 'CN84', result)
            self.assertFalse(r.history('FN31', 'CN84', ts, 14.175))
            r.remove('TEST')
            self.assertFalse(r.favorites)
            r.close()

    def test_countdown_and_gaps(self):
        hours = [fixtures.sample(i, m) for i, m in enumerate([45, 52, 55, 44])]
        self.assertEqual(transition(hours, 14.175, 100000), ('Opens 1h 00m', '2h 00m'))
        self.assertEqual(transition(hours[1:], 14.175, 103600), ('Closes 2h 00m', '2h 00m'))
        self.assertEqual(transition(hours[::2], 14.175, 100000), ('—', '—'))
        self.assertEqual(trend(hours, 0, 14.175), '↑7.0')
        self.assertEqual(trend(hours, 2, 14.175), '↓11.0')
        profile = Profile(
            (
                Segment((0, 0), 'AA00', 'AB01', 1, forecast=hours),
                Segment(
                    (0, 0),
                    'AB01',
                    'AC02',
                    2,
                    forecast=(Prediction(103600, {14.175: Cell(11, 80, -120)}),),
                ),
            )
        )
        self.assertIn('S2 · 11.0', bottleneck(profile, 103600, 14.175))
        self.assertIn('partial', bottleneck(profile, 100000, 14.175))

    def test_greyline_equinox(self):
        noon = datetime(2026, 3, 20, 12, tzinfo=timezone.utc).timestamp()
        self.assertGreater(elevation(noon, 0, 0), 85)
        self.assertLess(elevation(noon, 0, 180), -85)
        info = greyline('CN85', 'CN86', noon, False)
        self.assertIn('sunrise', info)
        self.assertIn('sunset', info)
        self.assertNotIn('None in', info)

    def test_reports_match_either_direction_and_expire(self):
        xml = '<receptionReports><receptionReport senderLocator="FN31aa" receiverLocator="CN85" frequency="14074000" flowStartSeconds="9900"/></receptionReports>'
        with patch.object(feeds, 'read', return_value=xml) as get:
            rows = feeds.spots('PSK', 'CN85pm')
            self.assertNotIn('pm', get.call_args.args[0])
        with patch.object(
            feeds, 'read', return_value=json.dumps({'data': [[9980, 'CN85', 'EN34', 14097055]]})
        ):
            rows += feeds.spots('WSPR', 'CN85')
        self.assertEqual(feeds.counts(rows, 'FN31', 10000)['20m'], [2, 1])
        self.assertEqual(feeds.counts(rows, 'FN31', 20000)['20m'], [0, 0])

    def test_noaa_grids(self):
        stamp = datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M')
        text = (
            '# Product Valid At : '
            + stamp
            + ' UTC\n'
            + '\n'.join(str(y) + ' |' + ' 2.0' * 90 for y in range(89, -90, -2))
        )
        with patch.object(feeds, 'read', return_value=text):
            self.assertEqual(png_size(feeds.layer('drap')[0]), (90, 90))
        with patch.object(
            feeds,
            'read',
            return_value=json.dumps({'Forecast Time': stamp, 'coordinates': [[0, 32, 50]]}),
        ):
            self.assertEqual(png_size(feeds.layer('aurora')[0]), (360, 180))


class PlannerUI(unittest.TestCase):
    setUp = fixtures.ForecastTests.setUp
    click = fixtures.ForecastTests.click
    finish = fixtures.ForecastTests.finish
    show = fixtures.ForecastTests.show
    control = fixtures.ForecastTests.control

    def paint(self):
        return str(self.fake.paint(TAB, width=587, height=454))

    def test_weak_samples_and_zero_history(self):
        self.rows[:2] = [fixtures.sample(0, 0), fixtures.sample(1, 14.8)]
        self.show()
        self.control('forecast-tools', 'save')
        ops = self.paint()
        self.assertIn('#20334b', ops)
        self.assertIn('#256899', ops)
        self.control('tools', 'history')
        with patch.object(self.tab.planner.records, 'history',
                          return_value=[(100000, 14.8, 90), (13600, 0, 90)]):
            self.assertIn('+14.8 pp', self.paint())

    def test_favorite_grid_and_select(self):
        self.show()
        self.control('forecast-tools', 'save')
        self.assertIn('W1AW', self.paint())
        self.control('tools', 'add')
        self.fake.answer_ask({'name': 'K2TEST', 'grid': 'CN87'})
        self.fake.pump()
        self.finish()
        self.assertIn('K2TEST', self.paint())
        self.fake.pointer(TAB, 'down', 35, 137, button='left')
        self.fake.pump()
        self.assertEqual(self.tab.kind, 'forecast')
        self.assertEqual(self.overlay.remote, 'CN87')
        self.finish()
        self.assertIn('K2TEST', self.paint())

    def test_custom_frequency_slider_and_time(self):
        self.show()
        self.control('band', 'frequency')
        self.fake.answer_ask({'mhz': '14.074005'})
        self.fake.pump()
        self.assertIn('20m · 14.175 MHz', self.paint())
        self.assertNotIn('14.074005', self.paint())
        self.control('hour', 6)
        self.control('forecast-tools', 'local')
        self.assertIn('Local', self.paint())
        self.assertEqual(self.tab.selected_hour, 6)
        self.control('forecast-tools', 'segments')
        self.assertIn('change/h', self.fake.asks[-1].text)

    def test_history_and_greyline(self):
        self.show()
        self.control('forecast-tools', 'grey')
        self.assertIn('Shared twilight', self.fake.asks[-1].text)
        self.control('forecast-tools', 'history')
        self.assertIn('Δ 24 h', self.paint())
        self.control('record', False)
        self.assertFalse(self.tab.planner.records.enabled)

    def test_solar_reports_throttling_and_error(self):
        with patch.object(feeds, 'solar', return_value=[('Kp', '2.33', 'today')]):
            self.control('tools', 'solar')
            self.finish()
            self.assertIn('2.33', self.paint())
        with patch.object(feeds, 'spots', side_effect=[[(99999, 14.07, 'FN31')], OSError('offline')]):
            self.control('tools', 'spots')
            self.finish()
            self.finish()
            self.assertIn('offline', self.paint())
            self.assertIn('1 / 0', self.paint())
            self.control('reload')
            self.assertFalse(self.jobs)

    def test_layer_clipped_and_switchable(self):
        import test_plugin

        self.tab.charts['muf'] = test_plugin.Chart(test_plugin.png(), 2, 1, 'today')
        self.tab.uploaded.add('muf')
        with patch.object(feeds, 'layer', return_value=(test_plugin.png(), 'Aurora')):
            self.control('layers', 'aurora')
            self.finish()
        self.assertIn('prop-aurora', self.paint())
        self.control('layers', 'aurora')
        self.assertNotIn('prop-aurora', self.paint())
