"""GL resources owned by one current context; no Qt or CPU pixel transforms."""
from pathlib import Path
import math
import moderngl


class Renderer:
    def __init__(self, context):
        self.ctx = context
        shaders = Path(__file__).with_name('shaders')
        self.program = context.program(
            vertex_shader=(shaders / 'fullscreen.vert').read_text(),
            fragment_shader=(shaders / 'transform.frag').read_text())
        self.vao = context.vertex_array(self.program, [])
        self.program['source_image'].value = 0
        self.texture = None
        self._uniforms = {}
        self.upload_count = 0
        self.upload_bytes = 0
        self.readback_count = 0
        self.uniform_writes = 0

    @property
    def device(self):
        return self.ctx.info['GL_RENDERER']

    def upload(self, size, rgba):
        if min(size) < 1 or max(size) > self.ctx.info['GL_MAX_TEXTURE_SIZE']:
            raise ValueError('Image dimensions exceed the GPU texture limit.')
        if len(rgba) != size[0] * size[1] * 4:
            raise ValueError('Expected tightly packed RGBA8 data.')
        replacement = self.ctx.texture(size, 4, rgba, alignment=1)
        if self.texture is not None:
            self.texture.release()
        self.texture = replacement
        self.upload_count += 1
        self.upload_bytes += len(rgba)

    def _set(self, name, value):
        if self._uniforms.get(name) != value:
            self.program[name].value = value
            self._uniforms[name] = value
            self.uniform_writes += 1

    def draw(self, target, size, offset, samples=1, checker=False, viewport=None):
        if self.texture is None:
            raise RuntimeError('Open an image first.')
        if not math.isfinite(offset):
            raise ValueError('Offset must be finite.')
        if samples not in range(1, 9):
            raise ValueError('Supersampling must be between 1 and 8 per axis.')
        target.use()
        self.ctx.viewport = viewport or (0, 0, *size)
        self.ctx.disable(moderngl.BLEND | moderngl.DEPTH_TEST | moderngl.CULL_FACE)
        self.texture.use(0)
        self._set('wrap_offset', float(offset % 1.0))
        self._set('output_size', tuple(float(n) for n in size))
        self._set('viewport_origin', tuple(float(n) for n in self.ctx.viewport[:2]))
        self._set('samples_per_axis', samples)
        self._set('show_checker', checker)
        self.vao.render(mode=moderngl.TRIANGLES, vertices=3)

    def export_rgba(self, size, offset, samples):
        """One output-sized FBO, N*N evaluations/pixel, one final GPU readback."""
        limit = min(self.ctx.info['GL_MAX_TEXTURE_SIZE'], self.ctx.info['GL_MAX_RENDERBUFFER_SIZE'])
        if min(size) < 1 or max(size) > limit:
            raise ValueError(f'Output dimensions must be between 1 and {limit}.')
        # Bound allocation/readback cost for this first version (no tiled export yet).
        if size[0] * size[1] > 32_000_000:
            raise ValueError('This version supports up to 32 million output pixels.')
        texture = self.ctx.texture(size, 4)
        try:
            target = self.ctx.framebuffer(color_attachments=[texture])
            try:
                self.draw(target, size, offset, samples)
                data = target.read(components=4, alignment=1)
                self.readback_count += 1
                return data
            finally:
                target.release()
        finally:
            texture.release()

    def release(self):
        if self.texture is not None:
            self.texture.release()
            self.texture = None
        self.vao.release()
        self.program.release()
