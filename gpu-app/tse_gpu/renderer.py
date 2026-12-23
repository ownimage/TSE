"""GL resources owned by one current context; no Qt or CPU pixel transforms."""
from pathlib import Path
import moderngl

from .transforms import Wrap, Crop


class Renderer:
    def __init__(self, context):
        self.ctx = context
        shaders = Path(__file__).with_name('shaders')
        self._vertex_shader = (shaders / 'fullscreen.vert').read_text()
        self._fragment_shader = (shaders / 'transform.frag').read_text()
        self.program = None
        self.vao = None
        self._topology = None
        self.program_build_count = 0
        self.texture = None
        self._uniforms = {}
        self.upload_count = 0
        self.upload_bytes = 0
        self.readback_count = 0
        self.uniform_writes = 0
        self._prepare_stack(())

    def _prepare_stack(self, transforms):
        topology = tuple(type(node) for node in transforms)
        if any(kind not in (Wrap, Crop) for kind in topology):
            raise ValueError('Unsupported transform type.')
        if topology == self._topology:
            return
        declarations, steps = [], []
        # RenderService visits the last node first. Compose coordinates once per
        # output subsample, without rasterizing or filtering between transforms.
        for index in reversed(range(len(transforms))):
            name = f'node_{index}'
            if topology[index] is Wrap:
                declarations.append(f'uniform float {name}_offset;')
                steps.append(f'uv.x = fract(uv.x + {name}_offset);')
            else:
                declarations.append(f'uniform vec4 {name}_bounds;')
                # CropTransform: left+x*(right-left), lowY+y*(highY-lowY).
                # Legacy calls lowY "bottom"; our top-left UI calls it "top".
                steps.append(f'uv = {name}_bounds.xy + uv * '
                             f'({name}_bounds.zw - {name}_bounds.xy);')
        fragment = self._fragment_shader.replace('// TRANSFORM_UNIFORMS', '\n'.join(declarations))
        fragment = fragment.replace('// TRANSFORM_STEPS', '\n    '.join(steps))
        program = self.ctx.program(vertex_shader=self._vertex_shader, fragment_shader=fragment)
        try:
            vao = self.ctx.vertex_array(program, [])
            program['source_image'].value = 0
        except Exception:
            program.release()
            raise
        if self.vao is not None:
            self.vao.release()
            self.program.release()
        self.program, self.vao = program, vao
        self._topology = topology
        self._uniforms.clear()
        self.program_build_count += 1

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

    def draw(self, target, size, transforms=(), samples=1, checker=False, viewport=None):
        if self.texture is None:
            raise RuntimeError('Open an image first.')
        if samples not in range(1, 9):
            raise ValueError('Supersampling must be between 1 and 8 per axis.')
        self._prepare_stack(transforms)
        target.use()
        self.ctx.viewport = viewport or (0, 0, *size)
        self.ctx.disable(moderngl.BLEND | moderngl.DEPTH_TEST | moderngl.CULL_FACE)
        self.texture.use(0)
        for index, node in enumerate(transforms):
            if isinstance(node, Wrap):
                self._set(f'node_{index}_offset', float(node.offset % 1.0))
            else:
                self._set(f'node_{index}_bounds', (node.left, node.top, node.right, node.bottom))
        self._set('output_size', tuple(float(n) for n in size))
        self._set('viewport_origin', tuple(float(n) for n in self.ctx.viewport[:2]))
        self._set('samples_per_axis', samples)
        self._set('show_checker', checker)
        self.vao.render(mode=moderngl.TRIANGLES, vertices=3)

    def export_rgba(self, size, transforms=(), samples=1):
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
                self.draw(target, size, transforms, samples)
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
