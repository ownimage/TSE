"""Validate captured legacy evidence; no production Canny implementation yet."""
import gzip
import hashlib
import json
from pathlib import Path
import unittest
from PIL import Image


FIXTURES = Path(__file__).with_name('fixtures') / 'canny'


def load(name):
    with gzip.open(FIXTURES / (name + '.json.gz'), 'rt', encoding='utf-8') as stream:
        return json.load(stream)


class CannyContractTests(unittest.TestCase):
    def test_captured_artifacts_and_provenance_are_complete(self):
        files = json.loads((FIXTURES / 'files.json').read_text(encoding='utf-8'))
        for name, digest in files.items():
            with self.subTest(file=name):
                self.assertEqual(hashlib.sha256((FIXTURES / name).read_bytes()).hexdigest(), digest)
        index = json.loads((FIXTURES / 'index.json').read_text(encoding='utf-8'))
        self.assertEqual(len(index['cases']), 16)
        for case in index['cases']:
            self.assertIsInstance(load(case['name']), dict)
        provenance = json.loads((FIXTURES / 'provenance.json').read_text(encoding='utf-8'))
        self.assertIn('NY2.transform', provenance)
        self.assertIn('perception/src/test/resources/com/ownimage/perception/pixelMap/services/NY2.transform', provenance)
        self.assertTrue(any(p.endswith('.class') for p in provenance))

    def test_hysteresis_branch_exposes_legacy_omissions(self):
        case = load('hysteresis-branch')
        magnitude, width = case['magnitude'], case['width']
        expected = {i for i, v in enumerate(magnitude) if v >= case['high']}
        frontier = list(expected)
        while frontier:
            i = frontier.pop()
            x, y = i % width, i // width
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    nx, ny = x + dx, y + dy
                    if 0 <= nx < width and 0 <= ny < case['height']:
                        j = nx + ny * width
                        if magnitude[j] >= case['low'] and j not in expected:
                            expected.add(j)
                            frontier.append(j)
        actual = {i for i, v in enumerate(case['legacy']) if v > 0}
        self.assertEqual(len(expected), 13)
        self.assertEqual(len(actual), 4)
        self.assertTrue(actual < expected)

    def test_border_and_partial_alpha_discrepancies_are_explicit(self):
        case = load('semantic-probes')
        self.assertEqual(case['lookup_negative_x'], [31, 10])
        self.assertFalse(case['neighbor_negative_x_is_edge'])
        self.assertFalse(case['negative_y_present'])
        # Legacy adds its existing accumulated color a second time, even with
        # no pixels/lines. This is evidence for review, not a desired GPU result.
        self.assertEqual(case['partial_alpha_empty_canny'], [.25, .125, 0, .75])
        self.assertNotEqual(case['partial_alpha_empty_canny'], [.2, .1, 0, .5])
        self.assertAlmostEqual(case['then_white_fade_half'][3], .96875)

    def test_detector_stages_and_screen_orientation(self):
        for name in ('detector-default', 'detector-normalized'):
            case = load(name)
            w, h = case['width'], case['height']
            for stage in ('luminance', 'normalized_luminance', 'xConv', 'yConv', 'xGradient', 'yGradient', 'magnitude', 'hysteresis'):
                self.assertEqual(len(case[stage]), w * h, stage)
            self.assertEqual(case['low_integer'], 1)
            edges = set(map(tuple, case['raw_map']['edges']))
            image = Image.open(FIXTURES / (name + '-raw.png')).convert('L')
            # Independent screen-space check: PNG rows must reverse native Y.
            found = {(x, h - 1 - y) for y in range(h) for x in range(w) if image.getpixel((x, y)) != 0}
            self.assertEqual(found, edges)
        default, normalized = load('detector-default'), load('detector-normalized')
        self.assertEqual(default['luminance'], normalized['luminance'])
        self.assertNotEqual(normalized['luminance'], normalized['normalized_luminance'])
        image = Image.open(FIXTURES / 'detector-default-input.png')
        r, g, b, a = image.getpixel((0, image.height - 1))
        self.assertEqual(a, 0)
        self.assertAlmostEqual(default['luminance'][0], .299 * r + .587 * g + .114 * b, delta=.51)

    def test_ordered_cleanup_stages_and_closed_loop(self):
        case = load('loop')
        self.assertEqual(len(case['stages']), 12)
        self.assertEqual(case['stages'][0]['stage'], 'process01_reset')
        self.assertEqual(case['stages'][-1]['stage'], 'process09_connectNodes')
        chain, = case['final']['chains']
        self.assertTrue(chain['loop'])
        self.assertEqual(chain['pixels'][0], chain['pixels'][-1])
        self.assertEqual(len(chain['vertices']), len(chain['segments']) + 1)
        self.assertEqual(case['final']['dangling_node_chain_references'], 0)
        self.assertEqual(case['final']['node_links'][0]['chains'], [0])
        self.assertEqual(load('empty')['final']['chains'], [])

    def test_edit_actions_split_join_and_preserve_pixel_positions(self):
        case = load('straight')
        edits = case['edits']
        self.assertEqual([sum(len(c['vertices']) for c in e['map']['chains']) for e in edits[:3]], [3, 4, 3])
        original = case['final']['edges']
        for edit in edits[:5]:
            self.assertEqual(edit['map']['edges'], original)
        self.assertEqual(edits[3]['map']['chains'][0]['color'], [255, 0, 0, 255])
        self.assertEqual(edits[4]['map']['chains'][0]['thickness'], 'Thick')
        self.assertEqual([len(e['map']['chains']) for e in edits[5:8]], [2, 1, 2])
        self.assertEqual([len(e['map']['edges']) for e in edits[5:8]], [23, 24, 23])
        self.assertEqual(len(edits[8]['map']['chains']), 1)

    def test_quadratic_coefficients_match_independent_bernstein_samples(self):
        case = load('quadratic')
        segment = case['map']['chains'][0]['segments'][0]
        self.assertEqual(segment['kind'], 'quadratic')
        for t in (0, .1, .25, .5, .8, 1):
            for axis in (0, 1):
                p0, p1, p2 = (segment[k][axis] for k in ('p0', 'p1', 'p2'))
                expected = (1 - t) ** 2 * p0 + 2 * t * (1 - t) * p1 + t * t * p2
                actual = segment['a'][axis] * t * t + segment['b'][axis] * t + p0
                self.assertAlmostEqual(actual, expected, places=12)
        self.assertEqual(len(case['overlap_map']['chains']), 2)
        self.assertIn(case['overlap_selected'], case['overlap_candidates'])
        variants = [Image.open(FIXTURES / ('quadratic-' + name + '.png')).tobytes()
                    for name in ('Square', 'Straight', 'Curved')]
        self.assertEqual(len(set(variants)), 3)

    def test_saved_examples_are_distinct_complete_drawings(self):
        for name, size, chains in [('saved-ny2', (1074, 1520), 3742),
                                   ('saved-ny2-test', (1074, 1520), 3742),
                                   ('saved-newcastle', (1300, 940), 13384)]:
            case = load(name)
            m = case['map']
            self.assertEqual((m['width'], m['height']), size)
            self.assertEqual(len(m['chains']), chains)
            self.assertEqual(m['dangling_node_chain_references'], 0)
            self.assertTrue(all(0 <= i < chains for n in m['node_links'] for i in n['chains']))
            self.assertGreater(sum(s['kind'] == 'quadratic' for c in m['chains'] for s in c['segments']), 0)
            self.assertTrue(case['settings'])
        self.assertEqual(load('saved-ny2')['map'], load('saved-ny2-test')['map'])
        self.assertNotEqual(load('saved-ny2')['settings'], load('saved-ny2-test')['settings'])


if __name__ == '__main__':
    unittest.main()
