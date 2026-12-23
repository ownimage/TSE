"""Real OpenGL tests. Failure to create a GPU context is a test failure, not a skip."""
import unittest

import moderngl
from PIL import Image
from tse_gpu.renderer import Renderer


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

    def result(self, size, offset=0, samples=1):
        raw = self.renderer.export_rgba(size, offset, samples)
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
            self.renderer.draw(target, (8,8), 0)
            before = self.renderer.uniform_writes
            for offset in (.1, .2, .3):
                self.renderer.draw(target, (8,8), offset)
            self.assertEqual(self.renderer.uniform_writes - before, 3)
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
            self.renderer.draw(target, (2,1), 0, viewport=(3,4,2,1))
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


if __name__ == '__main__':
    unittest.main()
