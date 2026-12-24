"""GL resources owned by one current context; no Qt or CPU pixel transforms."""
from pathlib import Path
from collections import OrderedDict
import moderngl

from .transforms import TRANSFORM_TYPES
from .shader_nodes import shader_node, uniforms


class Renderer:
    def __init__(self, context):
        self.ctx = context
        shaders = Path(__file__).with_name('shaders')
        self._vertex_shader = (shaders / 'fullscreen.vert').read_text()
        self._fragment_shader = (shaders / 'transform.frag').read_text()
        self._fragment_shader = self._fragment_shader.replace('// TRANSFORM_HELPERS',
            (shaders / 'transform_helpers.glsl').read_text())
        self.program = None
        self.vao = None
        self._topology = None
        self._pipelines = OrderedDict()
        self.program_build_count = 0
        self.texture = None
        self._uniforms = {}
        self.upload_count = 0
        self.upload_bytes = 0
        self.readback_count = 0
        self.uniform_writes = 0
        self.source_generation = 0
        self._compute = None
        self._neighborhood = None
        self._prepare_stack(())

    def _compute_support(self):
        if self._compute is None:
            from .gl_compute import inspect_compute
            self._compute = inspect_compute(self.ctx)
        return self._compute

    @property
    def compute_capabilities(self):
        return self._compute_support()[0]

    @property
    def neighborhood(self):
        if self._neighborhood is None:
            from .neighborhood import NeighborhoodStages
            self._neighborhood = NeighborhoodStages(self)
        return self._neighborhood

    def _prepare_stack(self, transforms):
        topology = tuple(type(node) for node in transforms)
        if any(kind not in TRANSFORM_TYPES for kind in topology):
            raise ValueError('Unsupported transform type.')
        if topology == self._topology:
            return
        if topology in self._pipelines:
            self.program,self.vao,self._uniforms = self._pipelines[topology]
            self._pipelines.move_to_end(topology)
            self._topology = topology
            return
        declarations, steps = [], []
        # RenderService visits the last node first. Compose coordinates once per
        # output subsample, without rasterizing or filtering between transforms.
        for index in reversed(range(len(transforms))):
            node_declarations, code = shader_node(index, transforms[index])
            declarations.extend(node_declarations)
            steps.append(code)
        fragment = self._fragment_shader.replace('// TRANSFORM_UNIFORMS', '\n'.join(declarations))
        fragment = fragment.replace('// TRANSFORM_STEPS', '\n    '.join(steps))
        program = self.ctx.program(vertex_shader=self._vertex_shader, fragment_shader=fragment)
        try:
            vao = self.ctx.vertex_array(program, [])
            program['source_image'].value = 0
        except Exception:
            program.release()
            raise
        self.program, self.vao = program, vao
        self._topology = topology
        self._uniforms = {}
        self._pipelines[topology] = (program,vao,self._uniforms)
        # A bounded set keeps Before/After switching fast without retaining every
        # stack topology ever edited. All pipelines share the one source texture.
        if len(self._pipelines) > 8:
            _,(old_program,old_vao,_) = self._pipelines.popitem(last=False)
            old_vao.release()
            old_program.release()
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
        if self._neighborhood:
            self._neighborhood.invalidate_source()
        if self.texture is not None:
            self.texture.release()
        self.texture = replacement
        self.upload_count += 1
        self.upload_bytes += len(rgba)
        self.source_generation += 1

    def _set(self, name, value):
        if self._uniforms.get(name) != value:
            self.program[name].value = value
            self._uniforms[name] = value
            self.uniform_writes += 1

    def draw(self, target, size, transforms=(), samples=1, checker=False, viewport=None, *, sample_origin=None):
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
            for name, value in uniforms(node).items():
                self._set(f'node_{index}_{name}', value)
        self._set('output_size', tuple(float(n) for n in size))
        self._set('viewport_origin', tuple(float(n) for n in (sample_origin if sample_origin is not None else self.ctx.viewport[:2])))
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
        if self._neighborhood:
            self._neighborhood.release()
        if self.texture is not None:
            self.texture.release()
            self.texture = None
        for program,vao,_ in self._pipelines.values():
            vao.release()
            program.release()
        self._pipelines.clear()
