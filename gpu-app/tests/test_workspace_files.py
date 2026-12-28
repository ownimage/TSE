"""Bounded portable transform/property files, independently of window state."""
from dataclasses import asdict, replace
from pathlib import Path
import json
import tempfile
import unittest
import zipfile

from tse_gpu.preferences import Properties
from tse_gpu.transform_file import save_stack, read_stack
from tse_gpu.transforms import TRANSFORM_TYPES, CannyEdge, Crop, Wrap


class WorkspaceFileTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.path = Path(self.temporary.name)
        self.output = dict(width=123, height=71, dpi=150, samples=3)

    def test_stack_roundtrip_keeps_order_repeats_use_and_nested_canny_settings(self):
        nodes = tuple(replace(kind(), enabled=False) for kind in TRANSFORM_TYPES) + (Wrap(.2), Crop())
        path = self.path / 'stack.tsetransform'
        save_stack(path, nodes, self.output)
        loaded, output, drawings = read_stack(path)
        self.assertEqual(output, self.output)
        self.assertEqual(drawings, {})
        self.assertEqual([type(n) for n in loaded], [type(n) for n in nodes])
        for before, after in zip(nodes, loaded):
            if isinstance(before, CannyEdge):
                self.assertNotEqual(before.drawing_id, after.drawing_id)
                before = replace(before, drawing_id=after.drawing_id)
            self.assertEqual(before, after)
        save_stack(path, (), self.output)
        self.assertEqual(read_stack(path)[0], ())

    def test_invalid_stack_values_members_and_versions_are_rejected(self):
        path = self.path / 'stack.tsetransform'
        save_stack(path, (Crop(),), self.output)
        with zipfile.ZipFile(path) as archive:
            original = json.loads(archive.read('stack.json'))
        for mutate in (lambda m: m.update(version=2),
                lambda m: m['nodes'][0].update(type='Unknown'),
                lambda m: m['nodes'][0]['values'].update(left=True),
                lambda m: m['nodes'][0]['values'].update(left=1),
                lambda m: m['output'].update(samples=0),
                lambda m: m['nodes'][0].update(drawing='../escape')):
            manifest = json.loads(json.dumps(original))
            mutate(manifest)
            with zipfile.ZipFile(path, 'w') as archive:
                archive.writestr('stack.json', json.dumps(manifest))
            with self.assertRaises(ValueError):
                read_stack(path)
        with zipfile.ZipFile(path, 'w') as archive:
            archive.writestr('stack.json', json.dumps(original))
            archive.writestr('unexpected', b'')
        with self.assertRaises(ValueError):
            read_stack(path)

    def test_properties_roundtrip_and_defaults_create_independent_nodes(self):
        properties = replace(Properties(), auto_load_transforms=False, canny_size=64,
            foreground=(.1, .2, .3, .5), line_tolerance=2)
        path = self.path / 'default.tseproperties'
        properties.save(path)
        self.assertEqual(Properties.load(path), properties)
        a, b = properties.node(CannyEdge), properties.node(CannyEdge)
        self.assertNotEqual(a.drawing_id, b.drawing_id)
        self.assertEqual(a.generation.size, (64, 64))
        self.assertEqual(a.line_color, properties.foreground)
        self.assertEqual(a.generation.line_tolerance, 2)
        for values in (dict(auto_load_transforms=1), dict(width=0),
                dict(colour1=(float('nan'), 0, 0, 1)), dict(canny_size=True)):
            with self.assertRaises(ValueError):
                Properties(**values)

    def test_failed_save_preserves_previous_file(self):
        path = self.path / 'stack.tsetransform'
        save_stack(path, (Wrap(.3),), self.output)
        before = path.read_bytes()
        with self.assertRaises(ValueError):
            save_stack(path, (Crop(),), dict(self.output, width=-1))
        self.assertEqual(path.read_bytes(), before)


if __name__ == '__main__':
    unittest.main()
