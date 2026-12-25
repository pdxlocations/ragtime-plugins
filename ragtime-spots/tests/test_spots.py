from pathlib import Path
import sys
import unittest
import threading
import tempfile
import json
from unittest.mock import patch
from io import BytesIO
import gzip

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [
    str(ROOT / 'integrations/ragtime'),
    str(ROOT.parent / 'ragtime-prop/integrations/ragtime'),
]
import live
from main import make_plugin, TAB
from ragtime_plugin.fake import FakeRagtime
from spots import parse, fetch, Spot, LIMIT, HOST, read_cache, write_cache

ROW = (
    b'<receptionReport senderCallsign="AG7EW" receiverCallsign="K1PDX" '
    b'flowStartSeconds="100000" frequency="7067000" mode="DATA2G" '
    b'receiverLocator="CN85pk78" senderLocator="CN88" sNR="-9"/>'
)
SPOT = Spot(100000, 'AG7EW', 'K1PDX', 7067000, 'CN88', 'CN85pk', '-9')


def xml(*reports):
    return b'<receptionReports>' + b''.join(reports) + b'</receptionReports>'


class Reports(unittest.TestCase):
    def test_filter_and_deduplicate(self):
        rows, capped = parse(
            xml(
                ROW.replace(b'CN88', b''),
                ROW,
                ROW,
                ROW.replace(b'DATA2G', b'FT8'),
                ROW.replace(b'7067000', b'-9'),
                ROW.replace(b'AG7EW', b' '),
            )
        )
        self.assertEqual(rows, [SPOT])
        self.assertFalse(capped)
        self.assertEqual(rows[0].band, '40m')
        self.assertTrue(270 < rows[0].distance < 430)

    def test_raw_feed_retains_reports_without_grids(self):
        self.assertEqual(live.TOPIC, 'pskr/filter/v2raw/+/DATA2G/#')
        message = dict(
            sc='K1PDX',
            rc='AG7EW',
            md='DATA2G',
            rp=6,
            f=7067500,
            t=100002,
            t_tx=100000,
            sl='UNKNOWN',
            rl='CN88sw',
        )
        self.assertEqual(
            live.decode(json.dumps(message).encode()),
            Spot(100000, 'K1PDX', 'AG7EW', 7067500, '', 'CN88sw', '+6'),
        )

    def test_missing_grid_and_zero_snr(self):
        rows, _ = parse(xml(ROW.replace(b'CN88', b'').replace(b'-9', b'0')))
        self.assertIsNone(rows[0].distance)
        self.assertEqual(rows[0].snr, '+0')
        self.assertEqual(parse(xml(ROW.replace(b'-9', b'')))[0][0].snr, '—')

    def test_empty_error_and_cap(self):
        self.assertEqual(parse(xml()), ([], False))
        for data in (b'<html/>', xml(b'<error/>'), b'<!DOCTYPE test>' + xml()):
            with self.assertRaises(ValueError):
                parse(data)
        self.assertTrue(parse(xml(ROW * LIMIT))[1])

    def test_history_cache_rejects_stale_or_invalid_entries(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'spots.json'
            self.assertFalse(read_cache(path, 100000))
            write_cache(path, [SPOT])
            self.assertEqual(read_cache(path, 100001), [SPOT])
            self.assertEqual(read_cache(path, 272800), [SPOT])
            self.assertFalse(read_cache(path, 272801))
            path.write_text('bad data')
            self.assertFalse(read_cache(path, 100000))

    def test_https_query_and_gzip(self):
        reply = BytesIO(gzip.compress(xml(ROW)))
        reply.headers = {'Content-Encoding': 'gzip'}
        reply.geturl = lambda: 'https://' + HOST + '/query'
        with patch('spots.urlopen', return_value=reply) as get:
            self.assertEqual(fetch('test')[0], [SPOT])
        url = get.call_args.args[0].full_url
        self.assertIn('mode=DATA2G', url)
        self.assertIn('flowStartSeconds=-86400', url)
        self.assertIn('nolocator=1', url)
        self.assertIn('modify=all', url)
        self.assertIn('callsign=ZZZZZ', url)
        self.assertNotIn('K1PDX', url)


class BrowserTests(unittest.TestCase):
    def setUp(self):
        self.jobs = []
        self.now = 105520
        self.answer = [
            Spot(105000, 'K1PDX', 'W1AW', 14111000, 'CN85', '', '—'),
            SPOT,
            Spot(93000, 'VK2AA', 'W1AW', 14111000, 'QF56', 'FN31', '+3'),
        ]

        def download(version):
            if self.answer is None:
                raise OSError('Feed offline')
            return self.answer, False

        self.host = FakeRagtime(call='K1PDX', locator='CN85pk')
        self.cancel = threading.Event()

        def subscribe(deliver):
            self.deliver = deliver
            return self.cancel

        self.plugin = make_plugin(
            subscribe=subscribe,
            download=download,
            launch=self.jobs.append,
            clock=lambda: self.now,
            timer=lambda: self.now,
        )
        self.tab = self.plugin.spots
        self.host.attach(self.plugin)
        self.host.pump()

    def finish(self):
        self.jobs.pop(0)()
        self.host.pump()

    def control(self, key, value=None):
        self.host.control(TAB, key, value)
        self.host.pump()

    def paint(self, width=900, height=500):
        return str(self.host.paint(TAB, width=width, height=height))

    def test_logged_heardby_entries_only_and_no_duplicate_public_reports(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'paths.log'
            line = '1970-01-02T03:46:40Z\tAG7EW\t6.0\tDATA2G\t40 m\t7066000\t\theardby\tCN88sw\n'
            path.write_text(
                line
                + line.replace('heardby', 'D2G').replace('AG7EW', 'W1AW')
                + line.replace('DATA2G', 'FT8').replace('AG7EW', 'WK4AAA')
                + line.replace('1970-01-02', '1970-01-01')
                + 'invalid'
            )
            self.tab.log_path = path
            self.tab.cache = Path(folder) / 'recent.json'
            self.answer = []
            self.finish()
            self.control('log', True)
            self.control('scope', 'Heard_me')
            self.assertEqual(
                self.tab.visible, [Spot(100000, 'LOCAL', 'AG7EW', 7067500, '', 'CN88sw', '+6')]
            )
            self.assertFalse(self.tab.cache.exists())
            self.assertIn('LOCAL', self.paint())
            self.assertIn('7.06600', self.paint())
            self.control('log', False)
            self.assertFalse(self.tab.visible)
            self.control('log', True)
            spot = Spot(100000, 'K1PDX', 'AG7EW', 7067500, 'CN85', 'CN88sw', '+6')
            self.deliver('Live', spot)
            self.host.pump()
            self.assertEqual(self.tab.visible, [spot])
            self.assertEqual(read_cache(self.tab.cache, self.now), [spot])
            self.now += 86400
            self.tab.tick()
            self.assertFalse(self.tab.visible)

    def test_screenshot_window_and_cached_history(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'recent.json'
            self.tab.cache = path
            self.answer = [SPOT]
            self.now = SPOT.time + 3 * 3600
            self.finish()
            self.assertEqual(self.tab.visible, [SPOT])
            self.assertIn('AG7EW', self.paint())
            self.control('window', '2h')
            self.assertFalse(self.tab.visible)
            self.control('reset')
            self.assertEqual(self.tab.visible, [SPOT])
            self.assertEqual(read_cache(path, self.now), [SPOT])
            self.answer = []
            self.now += 900
            self.tab.tick()
            self.finish()
            self.assertEqual(self.tab.visible, [SPOT])
            self.now += 86400
            self.tab.tick()
            self.assertFalse(self.tab.visible)
            self.control('window', '24h')
            self.assertFalse(self.tab.visible)
            self.control('window', '48h')
            self.assertEqual(self.tab.visible, [SPOT])
            self.assertEqual(read_cache(path, self.now), [SPOT])
            self.now = SPOT.time + 172801
            self.tab.tick()
            self.assertFalse(self.tab.visible)
            self.assertEqual(read_cache(path, SPOT.time), [])

    def test_live_arrival_survives_history_and_pause_discards_late_messages(self):
        data = dict(md='DATA2G', t=105510, f=7067000, sc='AG7EW', rc='K1PDX', rp=0, rl='CN85pk78')
        spot = live.decode(json.dumps(data).encode())
        self.assertEqual(spot.snr, '+0')
        self.assertIsNone(live.decode(b'not json'))
        self.assertIsNone(live.decode(json.dumps(dict(data, md='FT8')).encode()))
        self.deliver('Live', spot)
        self.host.pump()
        self.assertEqual(self.tab.visible, [spot])
        self.finish()
        self.assertEqual(self.tab.visible[0], spot)
        self.deliver('Live', spot)
        self.host.pump()
        self.assertEqual(len(self.tab.visible), 4)
        self.control('auto', False)
        self.assertTrue(self.cancel.is_set())
        self.deliver('Live', spot)
        self.host.pump()
        self.assertEqual(self.tab.live_status, 'Paused')

    def test_usb_dial_table_preserves_signal(self):
        self.answer = [Spot(105000, 'N4EAC', 'AE5JE', 7111500, 'FM18', 'EM21', '-11')]
        self.finish()
        for width in (420, 900, 1200):
            table = self.paint(width)
            self.assertIn('Dial MHz', table)
            self.assertIn('7.11000', table)
        self.host.pointer(TAB, 'down', 56, 86)
        self.host.pump()
        self.assertIn('Signal 7,111,500 Hz', self.paint())

    def test_filters_and_station_menu(self):
        self.assertIn('Checking PSK Reporter', self.paint())
        self.finish()
        self.assertEqual(self.host.tabs[TAB]['title'], 'Spots')
        self.assertEqual(self.tab.window, '12h')
        self.assertEqual(len(self.tab.visible), 3)
        self.control('window', '2h')
        self.assertEqual(len(self.tab.visible), 2)
        self.assertIn('1h 32m', self.paint())
        self.control('scope', 'I_heard')
        self.assertEqual(self.tab.visible, [SPOT])
        self.control('scope', 'Heard_me')
        self.assertEqual(self.tab.visible, self.answer[:1])
        self.control('band', '40m')
        self.assertIn('No matching spots', self.paint())
        self.control('reset')
        self.control('search', 'cn88')
        self.assertEqual(self.tab.visible, [SPOT])
        self.host.invoke_menu('data2g-search', 'VK2AA')
        self.host.pump()
        self.assertEqual(self.tab.visible, self.answer[2:])
        self.assertFalse(self.jobs)
        self.assertFalse(self.host.sent)

    def test_selected_path_missing_grid_and_clear(self):
        self.finish()
        self.paint()
        self.host.pointer(TAB, 'down', 56, 120)
        self.host.pump()
        self.assertIn('7,067,000 Hz', self.paint())
        marks = self.host.globus_layers[TAB]['marks']
        self.assertEqual([m['kind'] for m in marks], ['path', 'point', 'point'])
        self.host.pointer(TAB, 'down', 56, 86)
        self.host.pump()
        self.assertIn('Grid missing', self.paint())
        self.assertEqual(len(self.host.globus_layers[TAB]['marks']), 1)
        self.control('window', '6h')
        self.assertNotIn(TAB, self.host.globus_layers)

    def test_globe_overview_respects_filter_and_close(self):
        self.finish()
        self.control('window', '2h')
        self.control('overview', True)
        self.assertEqual(len(self.host.globus_layers[TAB]['marks']), 4)
        self.control('band', '40m')
        self.assertEqual(len(self.host.globus_layers[TAB]['marks']), 3)
        self.host.close_tab(TAB)
        self.host.pump()
        self.assertNotIn(TAB, self.host.globus_layers)

    def test_rate_limit_extends_cooldown_and_leaves_live_enabled(self):
        from urllib.error import HTTPError

        def fail(version):
            raise HTTPError('https://example.org', 429, 'slow down', {'Retry-After': '1800'}, BytesIO())

        self.tab.download = fail
        self.finish()
        self.assertIn('HTTP 429', self.host.tabs[TAB]['status'])
        self.now += 901
        self.tab.tick()
        self.assertFalse(self.jobs)
        self.deliver('Live', SPOT)
        self.host.pump()
        self.assertIn('AG7EW', self.paint())

    def test_failure_and_expiry(self):
        self.tab.refresh()
        self.assertEqual(len(self.jobs), 1)
        self.finish()
        self.control('window', '2h')
        self.now += 899
        self.tab.tick()
        self.assertFalse(self.jobs)
        self.now += 1
        self.tab.tick()
        self.answer = None
        self.finish()
        self.assertIn('refresh failed', self.paint())
        self.assertIn('AG7EW', self.paint())
        self.now += 7201
        self.tab.tick()
        self.assertFalse(self.tab.visible)

    def test_empty_response_is_not_a_connection_error(self):
        self.answer = []
        self.finish()
        self.assertIn('No spots returned yet', self.paint())
        self.deliver('Live', None)
        self.host.pump()
        self.assertIn('Listening for DATA2G', self.paint())

    def test_close_during_load_and_reopen(self):
        self.host.close_tab(TAB)
        self.host.pump()
        self.finish()
        self.now += 600
        self.tab.tick()
        self.assertFalse(self.jobs)
        self.host.raise_window()
        self.host.pump()
        self.assertEqual(len(self.jobs), 1)
        self.answer = []
        self.finish()
        self.assertIn('AG7EW', self.paint())
        self.control('auto', False)
        self.now += 600
        self.tab.tick()
        self.assertFalse(self.jobs)

    def test_paging_and_sizes(self):
        self.answer = [
            Spot(105000 - i, f'K{i}ABC', 'W1AW', 14111000, 'CN85', 'FN31', '-1') for i in range(100)
        ]
        self.finish()
        for width, height in [(300, 160), (320, 200), (587, 454), (1000, 650)]:
            self.paint(width, height)
        self.control('next')
        self.assertGreater(self.tab.offset, 0)
        self.control('prev')
        self.assertEqual(self.tab.offset, 0)
        self.host.pointer(TAB, 'wheel', 100, 120, wheel=-1)
        self.host.pump()
        self.assertEqual(self.tab.offset, 3)
