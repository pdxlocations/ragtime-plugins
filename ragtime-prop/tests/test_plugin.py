from pathlib import Path
import struct
import sys
import unittest
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'integrations/ragtime'))
from ragtime_plugin.fake import FakeRagtime
from ragtime_prop.app import make_plugin, TAB, INTERVAL
from ragtime_prop.charts import Chart, png_size


def png():
    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
    return b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 2, 1, 8, 2, 0, 0, 0)) + chunk(b'IDAT', zlib.compress(b'\x00\xff\x00\x00\x00\xff\x00')) + chunk(b'IEND', b'')


class PluginTests(unittest.TestCase):
    def setUp(self):
        self.jobs = []
        self.requests = []
        self.fail = False
        def fetch(kind):
            self.requests.append(kind)
            if self.fail:
                raise OSError('Network unavailable')
            return Chart(png(), 2, 1, '2026-12-10 12:00 UTC')
        self.plugin = make_plugin(fetch=fetch, launch=self.jobs.append)
        self.fake = FakeRagtime()
        self.fake.attach(self.plugin)
        self.fake.pump()

    def finish(self):
        self.jobs.pop(0)()
        self.fake.pump()

    def test_native_chart_and_no_radio_transmissions(self):
        self.assertIn(TAB, self.fake.tabs)
        self.finish()
        ops = self.fake.paint(TAB, width=800, height=600)
        self.assertTrue(any(op[0] == 'image' for op in ops))
        self.assertEqual(self.fake.sent, [])
        self.assertEqual(png_size(self.fake.images['prop-muf']), (2, 1))

    def test_failed_refresh_preserves_previous_chart(self):
        self.finish()
        old = self.fake.images['prop-muf']
        self.fail = True
        self.fake.control(TAB, 'refresh')
        self.fake.pump()
        self.finish()
        self.assertEqual(self.fake.images['prop-muf'], old)
        self.assertIn('stale', self.plugin.propagation.status())

    def test_switch_during_download_does_not_show_wrong_chart(self):
        self.fake.control(TAB, 'chart', 'fof2')
        self.fake.pump()
        self.finish()  # MUF completes after foF2 selected
        self.assertFalse(any(op[0] == 'image' for op in self.fake.paint(TAB)))
        self.finish()
        self.assertTrue(any(op[:2] == ['image', 'prop-fof2'] for op in self.fake.paint(TAB)))

    def test_auto_pause_close_and_reopen(self):
        self.finish()
        self.fake.control(TAB, 'auto', False)
        self.fake.pump()
        self.fake.advance(INTERVAL)
        self.assertEqual(len(self.jobs), 0)
        self.fake.close_tab(TAB)
        self.fake.pump()
        self.fake.raise_window()
        self.fake.pump()
        self.assertIn(TAB, self.fake.tabs)
        self.assertTrue(any(op[0] == 'image' for op in self.fake.paint(TAB)))

    def test_manual_refresh_cooldown(self):
        self.finish()
        tab = self.plugin.propagation
        def refresh_enabled():
            controls = tab.toolbar()
            index = next(i for i, c in enumerate(controls) if c.get('id') == 'refresh')
            self.assertEqual(controls[index+1]['label'], 'Auto')
            return controls[index].get('enabled', True)

        self.assertTrue(refresh_enabled())
        self.fake.advance(INTERVAL - 60)
        self.fake.control(TAB, 'refresh')
        self.fake.pump()
        self.finish()
        self.assertFalse(refresh_enabled())
        self.fake.advance(60)
        self.finish()  # Scheduled refresh still runs.
        self.fake.advance(239)
        tab.control(TAB, 'refresh', None, '')
        self.assertFalse(self.jobs)
        self.assertFalse(refresh_enabled())
        self.fake.advance(1)
        self.assertTrue(refresh_enabled())
        self.fake.control(TAB, 'refresh')
        self.fake.pump()
        self.assertEqual(len(self.jobs), 1)

    def test_duplicate_refresh_is_coalesced(self):
        self.plugin.propagation.refresh()
        self.assertEqual(len(self.jobs), 1)

    def test_initial_failure_is_visible_on_canvas(self):
        self.fail = True
        self.finish()
        ops = self.fake.paint(TAB, width=800, height=600)
        self.assertTrue(any('Network unavailable' in str(op) for op in ops))

    def test_reject_invalid_png(self):
        with self.assertRaises(ValueError):
            png_size(b'<html>error</html>')

if __name__ == '__main__':
    unittest.main()
