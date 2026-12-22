from datetime import datetime, timezone
from pathlib import Path
import struct
import sys
import unittest
from unittest.mock import patch
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [
    str(ROOT / 'integrations/ragtime'),
    str(ROOT.parent / 'ragtime-prop/integrations/ragtime'),
]
from lightning import fetch, markers, pixels, timestamp, MAX_AGE
from main import make_plugin, LAYER
from ragtime_plugin.fake import FakeRagtime

STAMP = datetime(2026, 12, 22, 22, 30, tzinfo=timezone.utc)
XML = b"""<WMS_Capabilities xmlns="http://www.opengis.net/wms"><Layer>
<Name>ldn_lightning_strike_density</Name>
<Dimension name="time" default="2026-12-22T22:30:00Z"/>
</Layer></WMS_Capabilities>"""


def raster(raw):
    def chunk(kind, block):
        return (
            struct.pack('>I', len(block)) + kind + block + struct.pack('>I', zlib.crc32(kind + block))
        )

    return (
        b'\x89PNG\r\n\x1a\n'
        + chunk(b'IHDR', struct.pack('>IIBBBBB', 3, 2, 8, 3, 0, 0, 0))
        + chunk(b'PLTE', bytes.fromhex('000000 ff00ff ffffcc'))
        + chunk(b'tRNS', b'\x00\xff\xff')
        + chunk(b'IDAT', zlib.compress(raw))
        + chunk(b'IEND', b'')
    )


class LightningTests(unittest.TestCase):
    def test_palette_grouping_and_coordinate_order(self):
        samples = list(pixels(raster(bytes([0, 0, 2, 0, 0, 0, 0, 1])), 3, 2))
        self.assertEqual(samples, [(1, 0, 1), (2, 1, 11)])
        marks = markers(samples, STAMP)
        self.assertEqual(len(marks), 1)
        self.assertEqual(marks[0]['at'], dict(lat=79.85, lon=-179.75))
        self.assertIn('Very high', marks[0]['tip'])
        self.assertIn('22:30 UTC', marks[0]['tip'])

    def test_bounded_image(self):
        for bad in [raster(bytes(9)), raster(bytes(8))[:-2] + b'xx', b'<error/>']:
            with self.assertRaises(ValueError):
                list(pixels(bad, 3, 2))

    def test_busy_map_preserves_distant_light_activity(self):
        samples = [(x, y, 12) for x in range(0, 1800, 30) for y in range(0, 1050, 30)]
        marks = markers(samples + [(3599, 200, 1)], STAMP)
        self.assertLessEqual(len(marks), 180)
        self.assertTrue(any(m['at']['lon'] > 170 for m in marks))

    @patch('lightning.request', return_value=XML)
    def test_skip_old_and_unchanged_maps(self, request):
        self.assertEqual(timestamp(XML), STAMP)
        self.assertIsNone(fetch(STAMP, STAMP.timestamp))
        with self.assertRaises(ValueError):
            fetch(None, lambda: STAMP.timestamp() + MAX_AGE)
        self.assertEqual(request.call_count, 2)

    def test_globe_only_expiry_and_recovery(self):
        host = FakeRagtime()
        jobs = []
        now = lambda: STAMP.timestamp() + MAX_AGE - 10 + host.clock()
        marks = markers([(500, 400, 5)], STAMP)
        responses = iter([(STAMP, marks), None, (STAMP.replace(minute=59), marks)])

        def download(previous, clock):
            result = next(responses)
            if result is None:
                raise OSError('offline')
            return result

        host.attach(make_plugin(download, now, jobs.append))
        host.pump()

        def complete():
            jobs.pop()()
            host.pump()
            return host.globus_layers[LAYER]['marks']

        self.assertEqual(complete(), marks)
        host.advance(11)
        self.assertFalse(host.globus_layers[LAYER]['marks'])
        host.advance(290)
        self.assertFalse(complete())
        host.advance(301)
        self.assertEqual(complete(), marks)
        self.assertFalse(host.tabs)
        self.assertFalse(host.sent)
        self.assertFalse(host.errors)
