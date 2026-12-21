from pathlib import Path
import math
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'integrations/ragtime'))
from ragtime_plugin.fake import FakeRagtime
from ragtime_prop.app import make_plugin
from ragtime_prop.profile import Profile
from ragtime_prop.path_muf import LAYER, midpoint, centre, INTERVAL


from ragtime_prop.kc2g import PathForecast, Cell, Prediction, parse_prediction


def result(bcr, ts):
    return PathForecast(ts,(Prediction(ts,{14.175: Cell(bcr,92,-132)}),))


class PathTests(unittest.TestCase):
    def setUp(self):
        self.jobs = []
        self.fetches = []
        self.fail = False
        def fetch(home, remote):
            self.fetches.append((home, remote))
            if self.fail:
                raise OSError('Prediction offline')
            return result(21.5, 100000)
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
        self.assertTrue(any(m.get('label') == '20m BCR 21.5%' for m in marks))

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
        self.assertIn('20m BCR 21.5%', path['tip'])
        self.assertTrue(any(m.get('label') == '20m BCR 21.5%' for m in layer['marks']))
        self.assertEqual(self.fake.sent, [])

    def test_old_reply_cannot_replace_new_station(self):
        self.click()
        self.click('K7ABC', 'CN87')
        self.finish()
        self.assertEqual(self.fetches, [('CN85pm', 'FN31pr')])
        self.assertNotIn('20m BCR 21.5%', str(self.fake.globus_layers[LAYER]))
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
        self.assertTrue(any(m.get('label') == 'BCR unavailable' for m in marks))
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
        self.assertIn('20m BCR 21.5%', str(self.fake.globus_layers[LAYER]))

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
        self.assertIn('20m BCR 21.5%', str(self.fake.globus_layers[LAYER]))

    def test_multiline_failure_remains_a_valid_globus_layer(self):
        def failed(*_):
            raise OSError('Network error\nTry again\tLater')
        self.overlay.fetch = failed
        self.click()
        self.finish()
        self.assertIn('BCR unavailable', str(self.fake.globus_layers[LAYER]))

    def test_host_without_globus_does_not_use_globus_api(self):
        self.plugin.has_globus = False
        self.overlay.ready()
        self.click()
        self.finish()
        self.assertIn('20m BCR 21.5%', str(self.plugin.propagation.path_lines))
        self.assertNotIn(LAYER, self.fake.globus_layers)

    def test_next_utc_wrap_final_slot_and_failures(self):
        start = 23*3600+2700
        data = dict(run_info=dict(run_id=7,target_time=start), bands=[['20m',14.175]],
                    table=[[dict(bcr=i,pop=80,pr=-123) for i in range(25)]])
        data['muf'] = [dict(opmuf=i+5, muf10=i+4, muf50=i+3, muf90=i+2) for i in range(25)]
        hours = parse_prediction(data,start,(7,start)).forecast
        for hour in hours:
            bcr = hour.cells[14.175].bcr
            self.assertEqual(hour.muf,dict(opmuf=bcr+5, muf10=bcr+4, muf50=bcr+3, muf90=bcr+2))
        self.assertEqual([h.cells[14.175].bcr for h in hours], [23,*range(23),24])
        self.assertEqual(hours[-1].timestamp,start+24*3600)
        with self.assertRaises(ValueError):
            parse_prediction(data,start,(8,start))
        for bad, now in [(data,start+3601),([],start),({'error':'offline'},start),
                         (dict(data, table=[[dict(bcr=float('nan'))]]),start)]:
            with self.assertRaises(ValueError):
                parse_prediction(bad,now)
        data['table'][0].pop()
        self.assertFalse(parse_prediction(data,start).forecast[-1].cells)

    def test_missing_or_invalid_muf_preserves_band_data(self):
        data = dict(run_info=dict(target_time=86400), bands=[['20m', 14.175]],
                    table=[[dict(bcr=73, pop=94, pr=-120)] * 25])
        for muf in (None, {}, [], [None], [dict(opmuf=-1, muf50=True, muf90=float('nan'), muf10='10')]):
            hours = parse_prediction(dict(data, muf=muf), 86400).forecast
            self.assertEqual(hours[0].muf, {})
            self.assertEqual(hours[0].cells[14.175].bcr, 73)
        data['muf'] = [dict(muf50=12.3)] * 24
        hours = parse_prediction(data, 86400).forecast
        self.assertEqual(hours[0].mhz(), '—')
        self.assertEqual(hours[0].mhz('muf50'), '12.3')
        self.assertFalse(hours[24].muf)

    def test_midpoint_crosses_dateline_and_locators_use_centres(self):
        self.assertEqual(centre('CN85'), (45.5, -123.0))
        lat, lon = midpoint('RJ90', 'AJ00')
        self.assertTrue(math.isfinite(lat))
        self.assertGreater(abs(lon), 170)

if __name__ == '__main__':
    unittest.main()
