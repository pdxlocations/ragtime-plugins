import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'integrations/ragtime'))
from ragtime_plugin import FakeRagtime
from ragtime_prop.app import TAB, make_plugin
from ragtime_prop.signals import band_of, colour
from ragtime_prop.profile import Profile
from test_path_muf import result


class SignalsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.now = int(time.time())
        self.row = dict(
            call='WG1V',
            locator='FN42',
            band='20 m',
            dial_hz=14110000,
            heard_s=self.now - 120,
            snr_db=-12,
        )
        self.host = FakeRagtime(
            call='K1PDX',
            locator='CN85pk',
            desk_read=True,
            desk=dict(
                stations=[self.row],
                rig=dict(dial_hz=7110000, band='40 m'),
                gear=dict(name='E2C', path_snr_db=0, snr_from='WG1V'),
                ragchew=dict(active=True, peer='WG1V'),
            ),
        )
        self.jobs = []
        self.plugin = make_plugin(
            launch=self.jobs.append,
            path_fetch=lambda *_: result(75, self.now),
            profile_fetch=lambda *_: Profile(()),
        )
        self.tab = self.plugin.propagation
        self.live = self.tab.signals
        self.live.path = Path(self.tmp.name) / 'signals.json'
        self.host.attach(self.plugin)
        self.host.pump()
        self.jobs.clear()
        self.control('tools', 'signals')
        self.addCleanup(self.tab.planner.records.close)

    def control(self, key, value):
        self.host.control(TAB, key, value)
        self.host.pump()

    def paint(self, width=800, height=500):
        return str(self.host.paint(TAB, width=width, height=height))

    def test_permission_and_lifecycle(self):
        self.assertIn('WG1V', self.paint())
        self.assertIn('Auto path SNR +0.0', self.paint())
        self.host.set_desk_read(False)
        self.host.pump()
        self.assertIn('May read', self.paint())
        self.assertFalse(self.live.rows)
        self.host.advance(15)
        self.assertFalse(self.host.errors)
        self.host.set_desk_read(True)
        self.host.pump()
        self.assertEqual(len(self.live.rows), 1)
        self.host.close_tab(TAB)
        self.host.pump()
        self.assertFalse(self.live.allowed)
        self.assertFalse(self.host.sent)

    def test_poll_dedup_null_and_activity(self):
        self.host.advance(20)
        self.assertEqual(len(self.live.rows), 1)
        self.control('signal-options', 'colour')
        self.assertEqual(self.tab.visible_stations()[0]['colour'], colour(-12))
        self.row.update(heard_s=self.now, snr_db=0)
        self.host.advance(10)
        self.assertIn('↑ +12.0', self.paint())
        self.assertEqual(len(self.live.rows), 2)
        self.assertEqual(self.tab.visible_stations()[0]['colour'], colour(0))
        self.host.desk['stations'].append(dict(self.row, call='W1XYZ', locator='', snr_db=None))
        self.host.advance(10)
        self.assertEqual(next(self.live.activity())[:3], ['20m', '2', '-6.0'])
        self.assertEqual(len(self.tab.visible_stations()), 1)
        self.control('signal-bands', True)
        self.assertIn('Median dB', self.paint())
        self.assertFalse(self.host.errors)

    def test_follow_and_override(self):
        self.assertFalse(self.jobs)
        self.control('signal-options', 'follow')
        self.assertEqual(self.tab.band, '40m')
        self.host.desk['rig'] = None
        self.host.advance(10)
        self.assertEqual(self.tab.band, '40m')
        self.control('signal-options', 'session')
        self.assertEqual(self.plugin.path_overlay.remote, 'FN42')
        self.host.advance(10)
        self.assertEqual(len(self.jobs), 1)
        self.tab.select_band('15m')
        self.assertNotIn('follow', self.live.options)
        self.assertEqual(band_of({'dial_hz': 14109500}), '20m')
        self.assertFalse(self.host.sent)

    def test_comparison_and_graph(self):
        self.paint()
        self.host.pointer(TAB, 'down', 40, 128)
        self.host.pump()
        self.jobs.pop()()
        self.host.pump()
        self.assertIn('BCR 75.0%', self.paint())
        self.assertIn('RX -12.0', self.paint())
        for w, h in [(360, 180), (480, 400), (1100, 800)]:
            self.paint(w, h)
        self.assertFalse(self.host.errors)

    def test_alerts_and_recording(self):
        self.assertFalse(self.host.asks)
        self.assertFalse(self.live.path.exists())
        self.control('signal-options', 'record')
        self.control('signal-options', 'alerts')
        self.row.update(heard_s=self.now, snr_db=-4)
        self.host.advance(10)
        self.assertEqual(len(self.host.asks), 1)
        self.host.advance(10)
        self.assertEqual(len(self.host.asks), 1)
        self.host.set_desk_read(False)
        self.host.pump()
        self.host.set_desk_read(True)
        self.host.pump()
        self.assertEqual(len(self.live.rows), 2)
        self.control('signal-options', 'record')
        self.assertFalse(self.live.path.exists())

    def test_region_alert_and_expiry(self):
        self.control('signal-options', 'alerts')
        self.row.update(call='DX1', locator='JO22', heard_s=self.now)
        self.host.advance(10)
        self.assertIn('new field JO', self.host.asks[0].text)
        self.live.consume({}, self.now + 86401)
        self.assertFalse(self.live.rows)

    def test_delayed_response_cannot_restore_permission(self):
        replies = []
        self.plugin.get_state = lambda sections, done, failed: replies.append(done)
        self.host.advance(10)
        self.host.set_desk_read(False)
        self.host.pump()
        replies[0](self.host.desk)
        self.assertFalse(self.live.rows)
        self.assertFalse(self.live.latest)
        self.host.advance(20)
        self.assertEqual(len(replies), 1)

    def test_missing_grid_and_different_bands(self):
        self.row.update(locator='', band='40 m', dial_hz=7110000, heard_s=self.now)
        self.host.advance(10)
        self.assertEqual(self.tab.lookup('WG1V')['locator'], 'FN42')
        self.assertEqual(len(list(self.live.activity())), 2)
        self.assertEqual(self.tab.lookup('WG1V')['band'], '40m')
        self.assertIn('7.11000', self.paint())

    def test_error_recovers_and_avoids_session_repeat(self):
        original = self.plugin.get_state
        self.plugin.get_state = lambda sections, done, failed: failed(None)
        self.host.advance(10)
        self.assertIn('retrying', self.tab.status())
        self.plugin.get_state = original
        self.host.advance(10)
        self.assertFalse(self.live.warning)
        self.assertFalse(self.host.asks)
