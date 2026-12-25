"""Exercise station provenance and map selection through the existing API."""
import math
from pathlib import Path
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import test_map_view as maps
from ragtime_prop.app import TAB
from test_path_muf import result
from ragtime_prop.profile import Profile, Segment


class StationOverlayTests(unittest.TestCase):
    finish = maps.InteractionTests.finish
    paint = maps.InteractionTests.paint
    event = maps.InteractionTests.event

    def setUp(self):
        maps.InteractionTests.setUp(self)
        self.tab = self.plugin.propagation
        self.overlay = self.plugin.path_overlay
        self.overlay.fetch = lambda *_: result(21.5, int(time.time()))
        self.overlay.profile_fetch = lambda *_: Profile(())

    def test_direct_grid_updates_path_without_station_or_favorite(self):
        for view, raw, expected in [('muf', ' fn31 ', 'FN31'), ('forecast', 'jo22AB', 'JO22ab')]:
            self.fake.control(TAB, 'chart', view)
            self.fake.pump()
            if view == 'muf':
                self.finish()
            self.fake.control(TAB, 'grid')
            self.fake.pump()
            self.fake.answer_ask({'grid': raw})
            self.fake.pump()
            self.finish()
            self.assertEqual(self.overlay.key, ('CN85pk', expected, expected))
            self.assertEqual(self.tab.kind, view)
            self.assertIn(expected, str(self.paint()))
        self.assertFalse(self.tab.stations)
        self.assertFalse(self.tab.planner.records.favorites)
        self.assertFalse(self.fake.sent)

    def test_invalid_grid_and_cancel_keep_previous_path(self):
        self.overlay.selected('K7TEST', 'CN87')
        self.finish()
        self.fake.control(TAB, 'grid')
        self.fake.pump()
        self.fake.answer_ask({'grid': 'FN31aa99'})
        self.fake.pump()
        self.assertIn('Invalid grid', self.fake.asks[0].text)
        self.assertEqual(self.fake.asks[0].values()['grid'], 'FN31aa99')
        self.fake.cancel_ask()
        self.fake.pump()
        self.assertEqual(self.overlay.key, ('CN85pk', 'K7TEST', 'CN87'))
        self.assertFalse(self.jobs)

    def test_globe_selection_is_not_claimed_as_heard(self):
        self.fake.globus_click(45.5, -123, station='K7TEST')
        self.fake.pump()
        station = self.tab.stations['K7TEST']
        self.assertIsNone(station['heard'])
        self.assertEqual(self.tab.visible_stations()[0]['colour'], '#c2a5ff')
        self.assertIn('reception time unavailable', str(self.tab.path_lines))
        self.assertEqual(self.fake.sent, [])

    def test_message_provenance_age_filter_and_selection_do_not_reset_heard(self):
        with patch('ragtime_prop.app.time.time', return_value=100000):
            self.plugin._notification('message', {'from': 'K7TEST', 'locator': 'CN85aa', 'heard': 98000, 'data': ''})
            self.fake.pump()
            self.assertEqual(self.tab.visible_stations()[0]['colour'], '#ffd166')
            self.tab.remember('K7TEST', 'CN85aa')
            self.assertEqual(self.tab.stations['K7TEST']['heard'], 98000)
            self.fake.control(TAB, 'age', '900')
            self.fake.pump()
            self.assertEqual(self.tab.visible_stations(), [])
            self.tab.heard(SimpleNamespace(sender='BAD', locator='unknown', heard=99999))
            self.assertNotIn('BAD', self.tab.stations)

    def test_click_station_and_blank_map_and_clear(self):
        self.tab.remember('K7TEST', 'CN85aa', time.time())
        self.paint()
        x, y, _ = self.view.hits[0]
        self.event('down', x, y)
        self.event('up', x, y)
        self.assertEqual(self.overlay.call, 'K7TEST')
        self.finish()
        ops = self.paint()
        self.assertIn('20m BCR 21.5%', str(ops))
        self.assertTrue(any(op[0] == 'lines' for op in ops))
        self.assertIn('Last heard', str(ops))
        self.event('down', 500, 400, shift=True)
        self.event('up', 500, 400, shift=True)
        self.assertEqual(self.overlay.remote, '')
        self.event('down', 550, 400)
        self.event('up', 550, 400)
        self.assertTrue(self.overlay.remote)
        self.assertNotEqual(self.overlay.call, 'K7TEST')
        self.assertEqual(self.fake.sent, [])

    def test_drag_does_not_select_and_hidden_stations_do_not_hit(self):
        self.tab.remember('K7TEST', 'CN85aa')
        self.paint()
        self.event('down', 500, 400)
        self.event('move', 550, 400)
        self.event('up', 550, 400)
        self.assertEqual(self.overlay.remote, '')
        self.fake.control(TAB, 'layers', 'stations')
        self.fake.pump()
        self.paint()
        self.assertEqual(self.view.hits, [])

    def test_project_inverse_full_map_and_dateline(self):
        self.view.u, self.view.v = .99, .5
        self.paint()
        for lat, lon in [(0, -179), (10, 179)]:
            for x, y in self.view.positions(lat, lon):
                actual = self.view.location(x, y)
                self.assertAlmostEqual(actual[0], lat)
                self.assertAlmostEqual(actual[1], lon)
        self.fake.control(TAB, 'full-map')
        self.fake.pump()
        self.paint()
        self.assertIsNone(self.view.location(0, 0))
        for x, y in self.view.positions(0, 0):
            self.assertAlmostEqual(self.view.location(x, y)[0], 0)

    def test_sparse_readings_leave_path_and_markers_clear(self):
        from dataclasses import replace
        self.tab.charts['muf'] = replace(self.tab.charts['muf'], mhz_at=lambda *_: 26.7)
        self.overlay.selected('DN83ir', 'DN83ir')
        self.overlay.draw(result(74.6, 100000))
        self.view.zoom = 8
        for width, height in [(955, 540), (1910, 1080)]:
            ops = self.paint(width, height)
            labels = [op for op in ops if op[0] == 'text' and op[3] == '26.7']
            self.assertGreater(len(labels), 0)
            self.assertLessEqual(len(labels), 12)
            for _, x, y, *_ in labels:
                for left, top, right, bottom in self.view.occupied:
                    self.assertFalse(left-18 <= x <= right+18 and top-9 <= y <= bottom+9)

    def test_fof2_refresh_updates_cached_segment_and_whole_path(self):
        ts = int(time.time())
        def prediction(*_):
            data = result(18.4, ts)
            data.forecast[0].muf['opmuf'] = self.mhz
            return data
        self.mhz = 24.1
        self.overlay.fetch = prediction
        self.overlay.profile_fetch = lambda *_: Profile((
            Segment((45, -120), 'CN85aa', 'FN31pr', 1500, ts, forecast=prediction().forecast),))
        self.tab.switch('fof2')
        self.finish()
        self.overlay.selected('REMOTE', 'FN31pr')
        self.finish()
        self.assertIn('S1 OP 24.1 MHz', str(self.paint()))
        for manual, value in [(True, 19.2), (False, 21.7)]:
            self.mhz = value
            if manual:
                self.fake.control(TAB, 'refresh')
                self.fake.pump()
            else:
                self.tab.tick()
            self.finish()
            self.finish()
            self.assertIn(f'S1 OP {value} MHz', str(self.paint()))
            self.assertEqual(self.overlay.result.forecast[0].mhz(), str(value))
            self.assertFalse(self.jobs)
        self.overlay.profile = Profile(())
        self.assertIn('OPMUF 21.7 MHz', str(self.paint()))
        self.assertNotIn('20m BCR 18.4%', [op[3] for op in self.paint() if op[0] == 'text'])

    def test_segment_values_and_layer_toggle(self):
        self.overlay.selected('REMOTE', 'FN31pr')
        self.overlay.profile = Profile((Segment((45, -120), 'CN85aa', 'FN31pr', 1500, 100000, forecast=result(18.4,100000).forecast),))
        self.overlay.draw(result(21.5,100000))
        self.assertIn('S1 18.4% LOW', str(self.paint()))
        self.overlay.profile.segments[0].forecast[0].muf['opmuf'] = 24.1
        self.assertIn('S1 OP 24.1 MHz', str(self.paint()))
        self.fake.control(TAB, 'layers', 'path')
        self.fake.pump()
        ops = self.paint()
        self.assertFalse(any(op[0] == 'lines' for op in ops))
        self.assertFalse(any(op[0] == 'text' and 'S1 18.4% LOW' in op[3] for op in ops))

    def test_recent_work_markers_and_lookup(self):
        from datetime import datetime, timezone
        def row(call, kind, grid, age):
            stamp = datetime.fromtimestamp(time.time()-age, timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
            return f'{stamp}\t{call}\t\t\t\t\t\t{kind}\t{grid}\n'

        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / 'paths.log'
            self.tab.log_path = log
            log.write_text(row('K1PDX','D2G','CN85',10) +
                           row('OLD','session','CN87',15*86400) +
                           row('K7TEST','locator','CN86ab',30) +
                           row('K7TEST','D2G','CN85',90000) +
                           row('K7TEST','work','BAD',10) +
                           row('W1NEW','heardby','FN42',300) +
                           row('BAD','D2G','',5))
            self.tab.station_tick()
            stations = {s['call']: s for s in self.tab.visible_stations()}
            self.assertEqual(set(stations), {'K7TEST','W1NEW'})
            self.assertIsNone(stations['W1NEW']['heard'])
            self.assertEqual(stations['K7TEST']['colour'], '#ffd166')
            self.assertEqual(stations['K7TEST']['locator'], 'CN86ab')
            self.paint()
            self.assertIn('K7TEST', [s['call'] for _, _, s in self.view.hits])
            self.fake.control(TAB, 'age', '900')
            self.fake.pump()
            self.assertNotIn('K7TEST', [s['call'] for s in self.tab.visible_stations()])
            self.fake.invoke_menu('prop-station-path', 'K7TEST', source='recent')
            self.fake.pump()
            self.assertEqual(self.overlay.remote, 'CN86ab')
            self.assertFalse(self.tab.pending_call)
            self.finish()
            with log.open('a') as stream:
                stream.write(row('K7TEST','locator','CN87aa',1))
            self.fake.globus_click(45.5, -123, station='K7TEST')
            self.fake.pump()
            self.assertEqual(self.overlay.remote, 'CN87aa')
            self.tab.remember('K7TEST','CN85bb',source='manual')
            self.assertEqual(self.tab.lookup('K7TEST')['locator'], 'CN85bb')
            log.unlink()
            self.assertIsNone(self.tab.lookup('W1NEW'))

    def test_station_menus_select_known_grid_from_both_lists(self):
        self.tab.remember('K7TEST', 'CN85aa')
        for source in ('recent', 'stations'):
            self.fake.invoke_menu('prop-station-path', 'K7TEST', source=source)
            self.fake.pump()
            self.assertEqual(self.overlay.remote, 'CN85aa')
            self.assertEqual(self.overlay.call, 'K7TEST')
            self.assertEqual(self.tab.pending_call, '')
            self.assertEqual(self.fake.tabs[TAB]['side'], [])
        self.assertEqual(self.fake.sent, [])

    def test_unknown_station_menu_requests_grid_without_guessing(self):
        self.fake.invoke_menu('prop-station-path', 'W1UNKNOWN', source='recent')
        self.fake.pump()
        self.assertEqual(self.overlay.remote, '')
        self.assertIn('Location needed', str(self.tab.path_lines))
        self.assertIn('station-grid', str(self.fake.tabs[TAB]['side']))
        self.assertEqual(self.jobs, [])
        self.fake.control(TAB, 'station-grid', 'BAD')
        self.fake.control(TAB, 'station-grid-use')
        self.fake.pump()
        self.assertEqual(self.overlay.remote, '')
        self.assertIn('valid', self.tab.grid_error)
        self.fake.control(TAB, 'station-grid', 'FN31pr')
        self.fake.control(TAB, 'station-grid-use')
        self.fake.pump()
        self.assertEqual(self.overlay.remote, 'FN31pr')
        self.assertEqual(self.overlay.call, 'W1UNKNOWN')
        self.assertIsNone(self.tab.stations['W1UNKNOWN']['heard'])
        self.assertEqual(self.tab.stations['W1UNKNOWN']['source'], 'manual')
        self.assertEqual(self.fake.tabs[TAB]['side'], [])
        self.assertEqual(self.fake.sent, [])

    def test_unknown_station_can_be_resolved_on_globe_or_cancelled(self):
        self.fake.invoke_menu('prop-station-path', 'K7TEST', source='stations')
        self.fake.pump()
        self.fake.globus_click(45.5, -123, station='K7TEST')
        self.fake.pump()
        self.assertTrue(self.overlay.remote)
        self.assertEqual(self.tab.pending_call, '')
        self.fake.invoke_menu('prop-station-path', 'UNKNOWN', source='recent')
        self.fake.pump()
        self.fake.control(TAB, 'station-grid-cancel')
        self.fake.pump()
        self.assertEqual(self.overlay.remote, '')
        self.assertEqual(self.fake.tabs[TAB]['side'], [])

    def test_path_across_dateline_has_no_world_wide_segment(self):
        self.plugin._notification('station', {'locator': 'RJ90aa'})
        self.fake.pump()
        self.overlay.selected('REMOTE', 'AJ00aa')
        ops = self.paint()
        segments = [op[1] for op in ops if op[0] == 'lines']
        self.assertTrue(segments)
        self.assertTrue(all(abs(p[2]-p[0]) < self.view.world[0]/2 for p in segments))
        self.assertTrue(all(math.isfinite(v) for p in segments for v in p))
