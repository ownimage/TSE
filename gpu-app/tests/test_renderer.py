"""Real OpenGL tests. Failure to create a GPU context is a test failure, not a skip."""
import unittest

import moderngl
from PIL import Image
from tse_gpu.renderer import Renderer
from tse_gpu.transforms import Wrap, Crop
from tse_gpu.transforms import TRANSFORM_TYPES, Border, CannyEdge


class RendererTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ctx = moderngl.create_standalone_context(require=330)
        print('OpenGL renderer:', cls.ctx.info['GL_RENDERER'])

    @classmethod
    def tearDownClass(cls):
        cls.ctx.release()

    def setUp(self):
        self.renderer = Renderer(self.ctx)

    def tearDown(self):
        self.renderer.release()

    def result(self, size, offset=0, samples=1, transforms=None):
        if transforms is None:
            transforms = (Wrap(offset),)
        raw = self.renderer.export_rgba(size, transforms, samples)
        return Image.frombytes('RGBA', size, raw, 'raw', 'RGBA', 0, -1)

    def test_identity_orientation_and_png_roundtrip(self):
        image = Image.new('RGBA', (3, 2))
        pixels = [(255,0,0,255), (0,255,0,255), (0,0,255,255),
                  (128,64,32,255), (10,20,30,128), (0,0,0,0)]
        image.putdata(pixels)
        self.renderer.upload(image.size, image.tobytes())
        result = self.result(image.size)
        self.assertEqual(result.tobytes(), image.tobytes())
        from io import BytesIO
        encoded = BytesIO()
        result.save(encoded, format='PNG')
        encoded.seek(0)
        self.assertEqual(Image.open(encoded).tobytes(), image.tobytes())

    def test_wrap_direction_and_periodicity(self):
        pixels = [(255,0,0,255), (0,255,0,255), (0,0,255,255), (255,255,255,255)]
        self.renderer.upload((4, 1), bytes(c for p in pixels for c in p))
        self.assertEqual(list(self.result((4,1), .25).get_flattened_data()), pixels[1:] + pixels[:1])
        self.assertEqual(self.result((4,1), 1).tobytes(), self.result((4,1), 0).tobytes())

    def test_control_changes_do_not_transfer_images(self):
        self.renderer.upload((2,2), bytes([30,60,90,255])*4)
        target = self.ctx.simple_framebuffer((8,8))
        try:
            self.renderer.draw(target, (8,8), (Wrap(),))
            before = self.renderer.uniform_writes
            builds = self.renderer.program_build_count
            program, vao, source = self.renderer.program, self.renderer.vao, self.renderer.texture
            for offset in (.1, .2, .3):
                self.renderer.draw(target, (8,8), (Wrap(offset),))
            self.assertEqual(self.renderer.uniform_writes - before, 3)
            self.assertEqual(self.renderer.program_build_count, builds)
            self.assertIs(self.renderer.program, program)
            self.assertIs(self.renderer.vao, vao)
            self.assertIs(self.renderer.texture, source)
            self.assertEqual(self.renderer.upload_count, 1)
            self.assertEqual(self.renderer.upload_bytes, 16)
            self.assertEqual(self.renderer.readback_count, 0)
        finally:
            target.release()

    def test_supersampling_averages_subpixels(self):
        self.renderer.upload((4,1), bytes([0,0,0,255, 255,255,255,255])*2)
        single = self.result((1,1), .125, 1).getpixel((0,0))[0]
        multiple = self.result((1,1), .125, 4).getpixel((0,0))[0]
        self.assertEqual(single, 0)
        self.assertLessEqual(abs(multiple - 128), 1)

    def test_transparent_pixels_do_not_bleed_color(self):
        self.renderer.upload((2,1), bytes([255,0,0,0, 0,0,255,255]))
        result = self.result((1,1)).getpixel((0,0))
        self.assertEqual(result[:3], (0,0,255))
        self.assertLessEqual(abs(result[3]-128), 1)

    def test_viewport_origin_does_not_shift_image(self):
        self.renderer.upload((2,1), bytes([255,0,0,255, 0,0,255,255]))
        target = self.ctx.simple_framebuffer((8,8), components=4)
        try:
            self.renderer.draw(target, (2,1), (Wrap(),), viewport=(3,4,2,1))
            row = target.read(viewport=(3,4,2,1), components=4, alignment=1)
            self.assertEqual(row, bytes([255,0,0,255, 0,0,255,255]))
        finally:
            target.release()

    def test_invalid_export_and_replacement(self):
        self.renderer.upload((1,1), bytes([255,0,0,255]))
        self.renderer.upload((1,1), bytes([0,0,255,255]))
        self.assertEqual(self.result((1,1)).getpixel((0,0)), (0,0,255,255))
        for size in ((0,1), (100000,1), (8000,8000)):
            with self.assertRaises(ValueError):
                self.result(size)
        with self.assertRaises(ValueError):
            self.result((1,1), samples=9)
        self.assertEqual(self.ctx.error, 'GL_NO_ERROR')

    def test_crop_rectangle_legacy_formula_and_top_left_orientation(self):
        image = Image.new('RGBA', (8,8))
        image.putdata([(x * 30, y * 30, 0, 255) for y in range(8) for x in range(8)])
        self.renderer.upload(image.size, image.tobytes())
        result = self.result((4,2), transforms=(Crop(.125, .25, .625, .5),))
        self.assertEqual(list(result.get_flattened_data()),
                         [(x * 30, y * 30, 0, 255) for y in (2,3) for x in (1,2,3,4)])
        identity = self.result(image.size, transforms=(Crop(0,0,1,1),))
        self.assertEqual(identity.tobytes(), image.tobytes())

    def test_stack_visits_last_transform_first(self):
        self.renderer.upload((8,1), bytes(c for x in range(8) for c in (x * 30, 0, 0, 255)))
        crop, wrap = Crop(.25, 0, .75, 1), Wrap(.25)
        # [Wrap, Crop] samples Wrap(Crop(uv)); the reversed list samples
        # Crop(Wrap(uv)). These exact source centers distinguish the two orders.
        first = self.result((4,1), transforms=(wrap, crop))
        second = self.result((4,1), transforms=(crop, wrap))
        self.assertEqual([p[0] for p in first.get_flattened_data()], [120,150,180,210])
        self.assertEqual([p[0] for p in second.get_flattened_data()], [90,120,150,60])

    def test_stack_removal_and_repeated_types(self):
        pixels = bytes(c for x in range(8) for c in (x * 30, 0, 0, 255))
        self.renderer.upload((8,1), pixels)
        combined = self.result((8,1), transforms=(Wrap(.125), Wrap(.25)))
        single = self.result((8,1), transforms=(Wrap(.375),))
        self.assertEqual(combined.tobytes(), single.tobytes())
        self.assertEqual(self.result((8,1), transforms=()).tobytes(), pixels)
        self.assertEqual(self.renderer.upload_count, 1)
        self.assertEqual(self.ctx.error, 'GL_NO_ERROR')

    def test_crop_composition_filters_only_at_final_source(self):
        self.renderer.upload((8,1), bytes([0,0,0,255, 255,255,255,255]) * 4)
        # Two crops map exactly to a single crop, at both preview and export
        # resolutions. Rasterizing an intermediate at source size blurs this.
        for size in ((8,1), (19,3)):
            for samples in (1,4):
                stack = (Crop(.125,0,.875,1), Crop(.25,0,.75,1))
                composed = (Crop(.3125,0,.6875,1),)
                self.assertEqual(self.result(size, samples=samples, transforms=stack).tobytes(),
                                 self.result(size, samples=samples, transforms=composed).tobytes())

    def test_reordering_crops_changes_values_without_recompiling(self):
        self.renderer.upload((16,1), bytes(c for x in range(16) for c in (x * 16, 0, 0, 255)))
        a, b = Crop(.125,0,.625,1), Crop(.25,0,.75,1)
        first = self.result((4,1), transforms=(a,b))
        builds = self.renderer.program_build_count
        writes = self.renderer.uniform_writes
        second = self.result((4,1), transforms=(b,a))
        self.assertEqual([p[0] for p in first.get_flattened_data()], [64,80,96,112])
        self.assertEqual([p[0] for p in second.get_flattened_data()], [80,96,112,128])
        self.assertEqual(self.renderer.program_build_count, builds)
        self.assertEqual(self.renderer.uniform_writes - writes, 2)

    def test_stack_parameter_edits_preserve_resources_and_only_write_dirty_uniform(self):
        self.renderer.upload((2,2), bytes([30,60,90,255])*4)
        target = self.ctx.simple_framebuffer((8,8))
        try:
            self.renderer.draw(target, (8,8), (Wrap(.2), Crop()))
            before = self.renderer.uniform_writes
            builds = self.renderer.program_build_count
            source = self.renderer.texture
            self.renderer.draw(target, (8,8), (Wrap(.2), Crop(left=.2)))
            self.assertEqual(self.renderer.uniform_writes - before, 1)
            self.assertEqual(self.renderer.program_build_count, builds)
            self.renderer.draw(target, (8,8), (Crop(left=.2), Wrap(.2)))
            self.assertEqual(self.renderer.program_build_count, builds + 1)
            builds = self.renderer.program_build_count
            self.renderer.draw(target, (8,8), (Wrap(.1), Wrap(.2)))
            self.renderer.draw(target, (8,8), (Wrap(.2), Wrap(.1)))
            self.assertEqual(self.renderer.program_build_count, builds + 1)
            self.assertIs(self.renderer.texture, source)
            self.assertEqual(self.renderer.upload_count, 1)
            self.assertEqual(self.renderer.readback_count, 0)
            self.assertEqual(self.ctx.error, 'GL_NO_ERROR')
        finally:
            target.release()

    def test_invalid_transform_state_is_rejected(self):
        for value in (float('nan'), float('inf')):
            with self.assertRaises(ValueError):
                Wrap(value)
        for bounds in ((.5,0,.5,1), (0,.9,1,.1), (-.1,0,1,1), (0,0,2,1),
                       (0,float('nan'),1,1)):
            with self.assertRaises(ValueError):
                Crop(*bounds)

    def test_comparison_switches_cache_pipelines_and_refresh_values(self):
        pixels = bytes(c for x in range(8) for c in (x*30,0,0,255))
        self.renderer.upload((8,1),pixels)
        before = (Wrap(.125),)
        after = (Wrap(.125),Crop(.25,0,.75,1))
        self.result((8,1),transforms=before)
        expected = self.result((8,1),transforms=after).tobytes()
        builds = self.renderer.program_build_count
        for _ in range(3):
            self.assertEqual(self.result((8,1),transforms=()).tobytes(),pixels)
            self.result((8,1),transforms=before)
            self.assertEqual(self.result((8,1),transforms=after).tobytes(),expected)
        self.assertEqual(self.renderer.program_build_count,builds)
        changed = self.result((8,1),transforms=(Wrap(.25),after[1])).tobytes()
        self.assertNotEqual(changed,expected)
        self.result((8,1),transforms=before)
        self.assertEqual(self.result((8,1),transforms=after).tobytes(),expected)
        self.assertEqual(self.renderer.upload_count,1)

    def test_comparison_cache_is_bounded_and_evicted_pipelines_rebuild(self):
        self.renderer.upload((1,1),bytes([30,60,90,255]))
        target = self.ctx.simple_framebuffer((8,8))
        try:
            for count in range(1,12):
                self.renderer.draw(target,(8,8),(Wrap(.1),)*count)
            self.assertLessEqual(len(self.renderer._pipelines),8)
            builds = self.renderer.program_build_count
            self.renderer.draw(target,(8,8),(Wrap(.1),))
            self.assertEqual(self.renderer.program_build_count,builds+1)
            self.assertEqual(self.renderer.upload_count,1)
            self.assertEqual(self.renderer.readback_count,0)
            self.assertEqual(self.ctx.error,'GL_NO_ERROR')
        finally:
            target.release()

    def test_disabled_transforms_and_masks_are_identity_in_export(self):
        image = Image.new('RGBA',(8,4))
        image.putdata([(x*30,y*60,20,255) for y in range(4) for x in range(8)])
        self.renderer.upload(image.size,image.tobytes())
        # Canny's bypass/composition is covered in its real 4.3 suite. Keep this
        # test on the independently supported 3.3 coordinate/mask pipeline.
        disabled = tuple(kind(enabled=False) for kind in TRANSFORM_TYPES if kind is not CannyEdge)
        for samples in (1,4):
            self.assertEqual(self.result(image.size,samples=samples,transforms=disabled).tobytes(),
                             self.result(image.size,samples=samples,transforms=()).tobytes())
        mixed = (Wrap(.25),Crop(left=.25,enabled=False),Border(left=.25,enabled=False))
        self.assertEqual(self.result(image.size,transforms=mixed).tobytes(),
                         self.result(image.size,transforms=(Wrap(.25),)).tobytes())
        self.assertEqual(self.renderer.upload_count,1)

    def test_use_toggle_in_preview_only_updates_one_uniform(self):
        self.renderer.upload((4,1),bytes([255,0,0,255, 0,255,0,255, 0,0,255,255, 255,255,255,255]))
        target = self.ctx.simple_framebuffer((4,1),components=4)
        try:
            self.renderer.draw(target,(4,1),(Wrap(.25),))
            transformed = target.read(components=4,alignment=1)  # Test-only readback.
            writes,builds = self.renderer.uniform_writes,self.renderer.program_build_count
            program,texture = self.renderer.program,self.renderer.texture
            self.renderer.draw(target,(4,1),(Wrap(.25,enabled=False),))
            identity = target.read(components=4,alignment=1)
            self.assertNotEqual(identity,transformed)
            self.assertEqual(identity[:4],bytes([255,0,0,255]))
            self.renderer.draw(target,(4,1),(Wrap(.25),))
            self.assertEqual(target.read(components=4,alignment=1),transformed)
            self.assertEqual(self.renderer.uniform_writes-writes,2)
            self.assertEqual(self.renderer.program_build_count,builds)
            self.assertIs(self.renderer.program,program)
            self.assertIs(self.renderer.texture,texture)
            self.assertEqual(self.renderer.upload_count,1)
            self.assertEqual(self.renderer.readback_count,0)
        finally:
            target.release()


if __name__ == '__main__':
    unittest.main()
