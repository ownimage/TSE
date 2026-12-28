"""Real GL 4.3 tests for step 1. Readbacks here are test-only evidence."""
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import gzip
import json
import struct
import time
import unittest
from unittest.mock import patch

import moderngl
from PIL import Image
from tse_gpu.renderer import Renderer
from tse_gpu.neighborhood import NeighborhoodSettings
from tse_gpu.gl_compute import ComputeUnavailable, inspect_compute
from tse_gpu.transforms import Wrap, Crop, Border


class NeighborhoodTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ctx = moderngl.create_standalone_context(require=430)
        print('Compute renderer:', cls.ctx.info['GL_RENDERER'])

    @classmethod
    def tearDownClass(cls):
        cls.ctx.release()

    def setUp(self):
        self.renderer = Renderer(self.ctx)
        self.renderer.upload((4,3), bytes([35,70,105,255])*12)
        self.target = self.ctx.simple_framebuffer((23,19))
        self.target.use()
        self.ctx.viewport = (2,3,11,9)
        self.stages = self.renderer.neighborhood

    def tearDown(self):
        self.renderer.release()
        self.target.release()
        self.assertEqual(self.ctx.error, 'GL_NO_ERROR')

    def complete(self, job):
        deadline = time.monotonic()+10
        while self.stages.busy:
            self.stages.advance(self.target, max_batches=8)
            self.assertIs(self.ctx.fbo, self.target)
            self.assertEqual(self.ctx.viewport, (2,3,11,9))
            if time.monotonic() > deadline:
                self.fail('Neighborhood GPU job did not complete.')
            time.sleep(.001)
        self.assertEqual(job.status, 'ready', job.error)
        return job.result

    def test_capabilities_and_33_feature_gate(self):
        caps = self.renderer.compute_capabilities
        self.assertTrue(caps.available, caps.reason)
        self.assertGreaterEqual(caps.limits['compute_images'], 2)
        unsupported, gl = inspect_compute(SimpleNamespace(version_code=330))
        self.assertFalse(unsupported.available)
        self.assertIsNone(gl)
        # The ordinary renderer still works when Canny is unavailable.
        renderer = Renderer(self.ctx)
        renderer._compute = unsupported, None
        try:
            renderer.upload((1,1), bytes([4,8,12,255]))
            with self.assertRaises(ComputeUnavailable):
                _ = renderer.neighborhood
            self.assertEqual(renderer.export_rgba((1,1)), bytes([4,8,12,255]))
        finally:
            self.target.use()
            renderer.release()

    def test_tuning_crop_samples_native_grid_and_keys_include_its_location(self):
        source=Image.new('RGBA',(40,35))
        source.putdata([(x*6,y*7,(x+y)*3,255) for y in range(35) for x in range(40)])
        self.renderer.upload(source.size,source.tobytes())
        settings=NeighborhoodSettings((23,19))
        for x,y in ((4,9),(10,3)):
            region=(x/40,y/35,(x+23)/40,(y+19)/35)
            job=self.stages.request('tuning',(),settings,sample_region=region)
            result=self.complete(job)
            expected=source.crop((x,y,x+23,y+19)).transpose(Image.Transpose.FLIP_TOP_BOTTOM).tobytes()
            self.assertEqual(result.texture('input').read(),expected)
            self.assertIs(self.stages.request('tuning',(),settings,sample_region=region),job)
        self.assertEqual(self.stages.counters.input_runs,2)
        self.assertEqual(self.renderer.upload_count,2)
        self.assertEqual(self.renderer.readback_count,0)
        for region in ((0,0,0,1),(-.1,0,.5,1),(0,0,1,float('nan'))):
            with self.assertRaises(ValueError):self.stages.request('tuning',(),settings,sample_region=region)

    def test_luminance_and_convolution_match_captured_java(self):
        folder = Path(__file__).with_name('fixtures')/'canny'
        with gzip.open(folder/'detector-default.json.gz', 'rt') as stream:
            reference = json.load(stream)
        image = Image.open(folder/'detector-default-input.png').convert('RGBA')
        # The detector fixture directly exposes RGB beneath alpha=0. Make it
        # opaque so the upstream premultiplied sampler preserves that RGB too.
        image.putalpha(255)
        self.renderer.upload(image.size, image.tobytes())
        result = self.complete(self.stages.request('canny-a', (), NeighborhoodSettings(image.size)))
        count = image.width*image.height
        for stage, oracle in [('luminance','luminance'), ('convolution_x','xConv'), ('convolution_y','yConv')]:
            actual = struct.unpack(f'{count}f', result.texture(stage).read())
            expected = reference[oracle]
            maximum = max(abs(a-b) for a,b in zip(actual,expected))
            with self.subTest(stage=stage, maximum_error=maximum):
                for a,b in zip(actual,expected):
                    self.assertLessEqual(abs(a-b), 1e-5+1e-5*abs(b))
        self.assertEqual(self.renderer.readback_count, 0)

    def test_tiled_prefix_uses_global_samples_alpha_and_inverse_order(self):
        source = Image.new('RGBA', (8,5))
        source.putdata([(x*31,y*50,90,(x+y)*20) for y in range(5) for x in range(8)])
        self.renderer.upload(source.size, source.tobytes())
        prefix = (Wrap(.17),Crop(.12,.08,.88,.94),Border(.1,.2,.8,.9,(.8,.2,.1,.3)))
        size = (523,311)
        result = self.complete(self.stages.request('canny-a', prefix, NeighborhoodSettings(size,samples=2)))
        self.assertEqual(result.texture('input').read(), self.renderer.export_rgba(size,prefix,samples=2))
        self.assertEqual(self.renderer.upload_count, 2)
        # Export releases its temporary FBO; restore the live test target before
        # subsequent allocations try to restore ModernGL's last framebuffer.
        self.target.use()

    def test_dependencies_reuse_resources_and_ignore_downstream_views(self):
        settings = NeighborhoodSettings((37,29))
        prefix = (Wrap(.1),)
        first_job = self.stages.request('canny-a', prefix, settings)
        first = self.complete(first_job)
        textures = {k:first.texture(k) for k in first.planes}
        runs = (self.stages.counters.input_runs,self.stages.counters.luminance_runs,self.stages.counters.convolution_runs)
        self.renderer.draw(self.target,(11,9),prefix+(Crop(),),viewport=(2,3,11,9))
        self.renderer.export_rgba((19,7), prefix+(Wrap(.25),),4)
        self.target.use()
        self.ctx.viewport = (2,3,11,9)
        self.assertIs(self.stages.request('canny-a',prefix,settings),first_job)
        self.assertEqual((self.stages.counters.input_runs,self.stages.counters.luminance_runs,self.stages.counters.convolution_runs),runs)
        second = self.complete(self.stages.request('canny-a',prefix,replace(settings,radius=2.,kernel_width=9)))
        self.assertIs(second.texture('input'),textures['input'])
        self.assertIs(second.texture('luminance'),textures['luminance'])
        self.assertIsNot(second.texture('convolution_x'),textures['convolution_x'])
        self.assertEqual(self.stages.counters.input_runs,1)
        self.assertEqual(self.stages.counters.luminance_runs,1)
        self.assertEqual(self.stages.counters.convolution_runs,2)
        self.assertEqual(self.stages.counters.shader_builds,2)
        self.assertEqual(self.renderer.upload_count,1)
        third = self.complete(self.stages.request('canny-a',(Wrap(.2),),settings))
        self.assertNotEqual(third.revisions['input'],second.revisions['input'])
        self.assertEqual(self.stages.counters.input_runs,2)

    def test_bypassed_prefix_changes_are_effective_identity(self):
        settings = NeighborhoodSettings((24,24))
        job = self.stages.request('canny-a',(Wrap(.2,enabled=False),),settings)
        self.complete(job)
        self.assertIs(self.stages.request('canny-a',(Wrap(.8,enabled=False),),settings),job)
        self.assertIs(self.stages.request('canny-a',(),settings),job)
        self.complete(self.stages.request('canny-a',(Wrap(.8),),settings))
        self.assertEqual(self.stages.counters.input_runs,2)

    def test_new_parameters_reuse_completed_stage_of_pending_job(self):
        settings = NeighborhoodSettings((31,27))
        first = self.stages.request('canny-a',(),settings)
        self.stages.advance(self.target,1)  # upstream input is complete; blur is not
        input_texture = first.planes['input'].texture
        self.assertIn('input',first.done)
        self.assertNotIn('luminance',first.done)
        second = self.stages.request('canny-a',(),replace(settings,radius=1.5))
        result = self.complete(second)
        self.assertEqual(first.status,'cancelled')
        self.assertIs(result.texture('input'),input_texture)
        self.assertEqual(self.stages.counters.input_runs,1)
        self.assertEqual(self.stages.counters.luminance_runs,1)
        self.assertEqual(self.stages.counters.convolution_runs,1)

    def test_cancellation_retains_last_result_and_prevents_stale_publication(self):
        initial = self.complete(self.stages.request('canny-a',(),NeighborhoodSettings((12,12))))
        large = NeighborhoodSettings((514,300))
        old = self.stages.request('canny-a',(Wrap(.1),),large)
        before = self.stages.counters.dispatches
        self.assertEqual(self.stages.advance(self.target,1),1)
        self.assertEqual(self.stages.counters.dispatches-before,1)
        self.assertTrue(initial.valid)
        new = self.stages.request('canny-a',(Wrap(.2),),large)
        self.assertEqual(old.status,'cancelled')
        latest = self.complete(new)
        self.assertIs(self.stages.entries['canny-a'].result,latest)
        self.assertFalse(initial.valid)
        self.assertFalse(old.planes)
        self.assertEqual(self.renderer.readback_count,0)

    def test_memory_failure_partial_allocation_and_source_replacement(self):
        settings = NeighborhoodSettings((16,16))
        valid = self.complete(self.stages.request('canny-a',(),settings))
        allocated = self.stages.counters.allocated_bytes
        self.stages.memory_budget = allocated+16
        with self.assertRaisesRegex(ValueError,'budget'):
            self.stages.request('canny-a',(Wrap(.1),),settings)
        self.assertTrue(valid.valid)
        self.assertEqual(self.stages.counters.allocated_bytes,allocated)
        with self.assertRaisesRegex(ValueError,'GPU limit'):
            self.stages.request('canny-a',(),NeighborhoodSettings((100000,1)))
        self.assertEqual(self.stages.counters.allocated_bytes,allocated)
        self.stages.memory_budget = 256*1024*1024
        original = self.ctx.texture
        calls = 0
        def failing(*args,**kwargs):
            nonlocal calls
            calls += 1
            if calls == 3:
                raise RuntimeError('Simulated allocation failure')
            return original(*args,**kwargs)
        with patch.object(self.ctx,'texture',side_effect=failing):
            with self.assertRaisesRegex(RuntimeError,'allocation'):
                self.stages.request('canny-a',(Wrap(.1),),settings)
        self.assertTrue(valid.valid)
        self.assertEqual(self.stages.counters.allocated_bytes,allocated)
        pending = self.stages.request('canny-b',(),NeighborhoodSettings((48,48)))
        self.renderer.upload((1,1),bytes([99,55,22,255]))
        self.assertFalse(valid.valid)
        self.assertEqual(pending.status,'cancelled')
        self.assertEqual(self.stages.counters.allocated_bytes,0)

    def test_independent_nodes_release_and_pending_context_cleanup(self):
        settings = NeighborhoodSettings((32,32))
        a = self.complete(self.stages.request('canny-a',(),settings))
        b = self.complete(self.stages.request('canny-b',(),settings))
        self.assertIsNot(a.texture('input'),b.texture('input'))
        self.stages.release_node('canny-a')
        self.assertFalse(a.valid)
        self.assertTrue(b.valid)
        pending = self.stages.request('canny-b',(Wrap(.1),),settings)
        self.stages.advance(self.target,1)
        self.renderer.release()
        self.renderer.release()
        self.assertEqual(pending.status,'cancelled')
        self.assertEqual(self.stages.counters.allocated_bytes,0)
        self.assertFalse(b.valid)


if __name__ == '__main__':
    unittest.main()
