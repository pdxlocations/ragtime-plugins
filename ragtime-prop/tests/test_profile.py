from dataclasses import replace
import math
import unittest
import test_path_muf as fixtures
from ragtime_prop.path_muf import LAYER
from test_path_muf import result
from ragtime_prop.profile import (Profile, reference_segments, fetch_profile,
                                  route_geometry, along_route)


class GeometryTests(unittest.TestCase):
    def test_short_path_has_no_reference_segments(self):
        self.assertEqual(reference_segments('CN85pm', 'CN87'), ())

    def test_long_route_uses_distinct_3000km_segments_inside_path(self):
        segments = reference_segments('CN85pm', 'JO22ab')
        length = route_geometry('CN85pm', 'JO22ab')[3]
        self.assertGreaterEqual(len(segments), 3)
        self.assertLessEqual(len(segments), 7)
        self.assertEqual(len({(s.home, s.remote) for s in segments}), len(segments))
        for s in segments:
            self.assertAlmostEqual(route_geometry(s.home, s.remote)[3], 3000, delta=15)
            self.assertGreaterEqual(s.km, 1500)
            self.assertLessEqual(s.km, length - 1500 + 1e-6)

    def test_dateline_poles_and_antipodes_produce_valid_points(self):
        for a, b in [('RJ90', 'AJ00'), ('AR09', 'RR99'), ('AJ00', 'RJ90')]:
            geometry = route_geometry(a, b)
            for fraction in [0, .25, .5, .75, 1]:
                lat, lon = along_route(geometry, geometry[3]*fraction)
                self.assertTrue(math.isfinite(lat) and math.isfinite(lon))
                self.assertTrue(-90 <= lat <= 90 and -180 <= lon <= 180)

    def test_segment_fetches_are_independent_and_preserve_partial_failure(self):
        segments = reference_segments('CN85pm', 'JO22ab')
        def fetch(a, b):
            if a == segments[1].home:
                raise OSError('offline')
            return result(12 if a == segments[0].home else 20, 100000)
        profile = fetch_profile('CN85pm', 'JO22ab', fetch)
        self.assertEqual(profile.segments[0].forecast[0].cells[14.175].bcr, 12)
        self.assertFalse(profile.segments[1].forecast)
        self.assertEqual(profile.segments[1].error, 'offline')
        self.assertEqual(profile.segments[-1].forecast[0].cells[14.175].bcr, 20)


class ProfileTests(unittest.TestCase):
    click = fixtures.PathTests.click
    finish = fixtures.PathTests.finish
    clear = fixtures.PathTests.clear
    def setUp(self):
        fixtures.PathTests.setUp(self)
        self.segments = reference_segments('CN85pm', 'JO22ab')
        self.overlay.profile_fetch = lambda *_: Profile(tuple(
            replace(s, forecast=result(10+i,100000).forecast, timestamp=100000) for i, s in enumerate(self.segments)))

    def test_profile_labels_and_lowest_summary_are_separate_from_path(self):
        self.click('PA0ABC', 'JO22ab')
        self.finish()
        marks = self.fake.globus_layers[LAYER]['marks']
        samples = [m for m in marks if m.get('id', '').startswith('segment-')]
        self.assertEqual(len(samples), len(self.segments))
        self.assertEqual([m['label'] for m in marks if 'label' in m], ['20m BCR 21.5%'])
        self.assertEqual(samples[0]['colour'], '#ffb347')
        self.assertIn('BCR 10.0%', samples[0]['tip'])
        self.assertIn('LOW', samples[0]['tip'])
        self.assertIn('UTC', samples[0]['tip'])
        self.assertIn('BCR 11.0%', samples[1]['tip'])
        self.assertTrue(all(len(m['tip']) <= 80 for m in samples))
        summary = str(self.plugin.propagation.path_lines)
        self.assertIn('20m BCR 21.5%', summary)
        self.assertIn('Lowest sampled segment: 10.0%', summary)
        self.assertIn('~3000 km', summary)
        ops = self.fake.paint('propagation', width=800, height=600)
        self.assertIn(['textcolour', '#ffffff'], ops)
        self.assertTrue(any(op[0] == 'text' and '20m BCR 21.5' in str(op) for op in ops))

    def test_one_globe_label_uses_path_muf_even_with_segment_samples(self):
        self.click('RM9', 'DN99nf')
        self.finish()
        path = result(33.5, 100000)
        path.forecast[0].muf['opmuf'] = 25.3
        segment = result(19, 100000)
        segment.forecast[0].muf['opmuf'] = 18.4
        for n in (0, 1, 2, 3):
            self.overlay.profile = Profile(tuple(
                replace(s, forecast=segment.forecast, timestamp=100000) for s in self.segments[:n]))
            self.overlay.draw(path)
            self.fake.pump()
            marks = self.fake.globus_layers[LAYER]['marks']
            self.assertEqual([m['label'] for m in marks if 'label' in m], ['OPMUF 25.3 MHz'])
            tips = {m['id']: m['tip'] for m in marks}
            self.assertIn('RM9', tips['station'])
            self.assertIn('33.5%', tips['route'])
            if n:
                self.assertIn('Segment OPMUF 18.4 MHz', tips['segment-1'])
            self.assertEqual('muf' in tips, n % 2 == 0)

    def test_partial_profile_does_not_claim_complete_minimum(self):
        self.overlay.profile_fetch = lambda *_: Profile((
            replace(self.segments[0], forecast=result(12,100000).forecast, timestamp=100000),
            replace(self.segments[1], error='offline')))
        self.click()
        self.finish()
        self.assertIn('Partial data', str(self.plugin.propagation.path_lines))
        self.assertIn('S2 —', str(self.plugin.propagation.path_lines))
        self.assertEqual(len(self.overlay.profile_cache), 0)
        marks = self.fake.globus_layers[LAYER]['marks']
        unavailable = next(m for m in marks if m.get('id') == 'segment-2')
        self.assertIn('BCR unavailable', unavailable['tip'])

    def test_failed_whole_path_does_not_hide_available_segments(self):
        self.fail = True
        self.click()
        self.finish()
        self.assertIn('BCR unavailable', str(self.plugin.propagation.path_lines))
        self.assertIn('Lowest sampled segment', str(self.plugin.propagation.path_lines))

    def test_clear_removes_readable_summary_too(self):
        self.click()
        self.finish()
        self.clear()
        self.assertNotIn('21.5', str(self.plugin.propagation.path_lines))
        self.assertNotIn('Lowest', str(self.plugin.propagation.path_lines))
