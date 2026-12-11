from pathlib import Path
import math
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'integrations/ragtime'))
from ragtime_plugin.fake import FakeRagtime
from ragtime_prop.app import make_plugin
from ragtime_prop.profile import Profile
from ragtime_prop.path_muf import LAYER, PathMUF, parse_prediction, midpoint, centre, INTERVAL


class PathTests(unittest.TestCase):
    def setUp(self):
        self.jobs = []
        self.fetches = []
        self.fail = False
        def fetch(home, remote):
            self.fetches.append((home, remote))
            if self.fail:
                raise OSError('Prediction offline')
            return PathMUF(21.5, 100000)
        self.plugin = make_plugin(path_fetch=fetch, profile_fetch=lambda *_: Profile(()), launch=self.jobs.append)
        self.fake = FakeRagtime(call='AG7EW', locator='CN85pm')
        self.fake.attach(self.plugin)
        self.fake.pump()
        self.jobs.clear()  # Main chart loading is unrelated to these tests.
        self.overlay = self.plugin.path_overlay
        self.now = 100000
        self.overlay.clock = lambda: self.now

    def click(self, station='W1AW', locator='FN31pr'):
        self.plugin._notification('globus.clicked', {
            'station': station, 'locator': locator, 'lat': 41.7, 'lon': -72.7})
        self.fake.pump()

    def finish(self):
        self.jobs.pop(0)()
        self.fake.pump()

    def clear(self):
        self.assertTrue(self.fake.globus_click(45, -123, shift=True))
        self.fake.pump()

    def test_arbitrary_globe_point_draws_path_and_muf(self):
        self.assertTrue(self.fake.globus_click(41.7, -72.7))
        self.fake.pump()
        self.finish()
        marks = self.fake.globus_layers[LAYER]['marks']
        self.assertEqual(self.fetches, [('CN85pm', 'FN31pq')])
        self.assertTrue(any(m.get('to') == {'locator': 'FN31pq'} for m in marks))
        self.assertTrue(any(m.get('label') == 'Path MUF 21.5 MHz' for m in marks))

    def test_context_menu_selects_point_and_clears_pending_path(self):
        self.fake.globus_menu('prop-path-select', 41.7, -72.7)
        self.fake.pump()
        self.assertIn(LAYER, self.fake.globus_layers)
        self.fake.globus_menu('prop-path-clear', 41.7, -72.7)
        self.fake.pump()
        self.finish()
        self.assertNotIn(LAYER, self.fake.globus_layers)

    def test_context_menu_selects_station(self):
        self.fake.globus_menu('prop-path-select', 41.7, -72.7, station='W1AW')
        self.fake.pump()
        self.finish()
        self.assertIn('W1AW', str(self.fake.globus_layers[LAYER]))

    def test_click_draws_short_path_and_current_muf_without_radio(self):
        self.click()
        self.assertEqual(len(self.jobs), 1)
        self.finish()
        layer = self.fake.globus_layers[LAYER]
        path = next(m for m in layer['marks'] if m['kind'] == 'path')
        self.assertEqual(path['from'], {'locator': 'CN85pm'})
        self.assertEqual(path['to'], {'locator': 'FN31pr'})
        self.assertIn('Path MUF 21.5 MHz', path['tip'])
        self.assertTrue(any(m.get('label') == 'Path MUF 21.5 MHz' for m in layer['marks']))
        self.assertEqual(self.fake.sent, [])

    def test_old_reply_cannot_replace_new_station(self):
        self.click()
        self.click('K7ABC', 'CN87')
        self.finish()
        self.assertEqual(self.fetches, [('CN85pm', 'FN31pr')])
        self.assertNotIn('Path MUF 21.5 MHz', str(self.fake.globus_layers[LAYER]))
        self.finish()
        self.assertIn('CN87', str(self.fake.globus_layers[LAYER]))
        self.assertNotIn('FN31pr', str(self.fake.globus_layers[LAYER]))

    def test_clear_during_download_does_not_redraw(self):
        self.click()
        self.clear()
        self.finish()
        self.assertNotIn(LAYER, self.fake.globus_layers)

    def test_cached_path_reused_and_refreshed_after_interval(self):
        self.click()
        self.finish()
        self.clear()
        self.click()
        self.assertEqual(self.jobs, [])
        self.now += INTERVAL
        self.overlay.tick()
        self.assertEqual(len(self.jobs), 1)

    def test_missing_locator_removes_previous_path(self):
        self.click()
        self.finish()
        self.click('UNKNOWN', '')
        self.assertNotIn(LAYER, self.fake.globus_layers)
        self.assertEqual(self.jobs, [])

    def test_failure_does_not_show_old_muf_as_current(self):
        self.click()
        self.fail = True
        self.finish()
        marks = self.fake.globus_layers[LAYER]['marks']
        self.assertTrue(any(m.get('label') == 'MUF unavailable' for m in marks))
        self.assertNotIn('21.5', str(marks))

    def test_click_retries_failure_and_coalesces_pending_requests(self):
        self.click()
        self.click()
        self.assertEqual(len(self.jobs), 1)
        self.fail = True
        self.finish()
        self.fail = False
        self.click()
        self.finish()
        self.assertIn('Path MUF 21.5 MHz', str(self.fake.globus_layers[LAYER]))

    def test_click_on_own_label_keeps_path(self):
        self.click()
        self.finish()
        self.plugin._notification('globus.clicked', {
            'mark': {'layer': LAYER, 'id': 'muf'}, 'lat': 46, 'lon': -96})
        self.fake.pump()
        self.assertIn(LAYER, self.fake.globus_layers)

    def test_native_station_hit_wins_over_plugin_mark(self):
        self.click()
        self.finish()
        self.assertTrue(self.fake.globus_click(47.6, -122.3,
                        station='K7ABC', mark=(LAYER, 'muf')))
        self.fake.pump()
        self.finish()
        self.assertEqual(self.overlay.call, 'K7ABC')
        self.assertEqual(self.fetches[-1], ('CN85pm', 'CN87uo'))
        self.assertIn('K7ABC', str(self.fake.globus_layers[LAYER]))

    def test_shift_clears_even_on_native_station_and_plugin_mark(self):
        self.click()
        self.finish()
        self.fake.globus_click(47.6, -122.3, station='K7ABC',
                               mark=(LAYER, 'muf'), shift=True)
        self.fake.pump()
        self.assertNotIn(LAYER, self.fake.globus_layers)
        self.assertEqual(self.jobs, [])

    def test_home_locator_change_refreshes_path(self):
        self.click()
        self.finish()
        self.plugin._notification('station', {'locator': 'IO91wm'})
        self.fake.pump()
        self.finish()
        self.assertEqual(self.fetches[-1], ('IO91wm', 'FN31pr'))

    def test_path_refreshes_while_chart_tab_is_closed(self):
        self.click()
        self.finish()
        self.fake.close_tab('propagation')
        self.fake.pump()
        self.now += INTERVAL
        self.fake.advance(INTERVAL)
        self.finish()
        self.assertEqual(len(self.fetches), 2)
        self.assertIn('Path MUF 21.5 MHz', str(self.fake.globus_layers[LAYER]))

    def test_multiline_failure_remains_a_valid_globus_layer(self):
        def failed(*_):
            raise OSError('Network error\nTry again\tLater')
        self.overlay.fetch = failed
        self.click()
        self.finish()
        self.assertIn('MUF unavailable', str(self.fake.globus_layers[LAYER]))

    def test_host_without_globus_does_not_use_globus_api(self):
        self.plugin.has_globus = False
        self.overlay.ready()
        self.click()
        self.finish()
        self.assertIn('Path MUF 21.5 MHz', str(self.plugin.propagation.path_lines))
        self.assertNotIn(LAYER, self.fake.globus_layers)

    def test_selects_nearest_hour_and_rejects_stale_or_invalid(self):
        rows = [{'ts': 100000, 'metrics': {'muf_sp': 18.4}},
                {'ts': 103600, 'metrics': {'muf_sp': 22.1}}]
        self.assertEqual(parse_prediction(rows, 103000).mhz, 22.1)
        for data, now in [(rows, 200000), ([], 100000),
                          ([{'ts': 100000, 'metrics': {'muf_sp': float('nan')}}], 100000)]:
            with self.assertRaises(ValueError):
                parse_prediction(data, now)

    def test_midpoint_crosses_dateline_and_locators_use_centres(self):
        self.assertEqual(centre('CN85'), (45.5, -123.0))
        lat, lon = midpoint('RJ90', 'AJ00')
        self.assertTrue(math.isfinite(lat))
        self.assertGreater(abs(lon), 170)

if __name__ == '__main__':
    unittest.main()
