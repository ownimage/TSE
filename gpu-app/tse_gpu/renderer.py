"""GL resources owned by one current context; no Qt or CPU pixel transforms."""
from pathlib import Path
from collections import OrderedDict
import hashlib
import json
import math
import moderngl

from .transforms import TRANSFORM_TYPES, CannyEdge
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
        self.source_digest = None
        self.drawing_io = dict(saves=0,loads=0,read_bytes=0,write_bytes=0)
        self._compute = None
        self._neighborhood = None
        self._pixel_graphs = None
        self._canny_drawings = {}
        self._empty_canny = None
        self._diagnostic = None
        self._fit_review = None
        self._canny_styles = None
        self._empty_geometry = None
        self._editors = None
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

    @property
    def pixel_graphs(self):
        if self._pixel_graphs is None:
            from .pixel_graph import PixelGraphs
            self._pixel_graphs=PixelGraphs(self)
        return self._pixel_graphs

    @property
    def editors(self):
        if self._editors is None:
            from .editor import Editors
            self._editors=Editors(self)
        return self._editors

    def canny_result(self,node):
        asset=self._canny_drawings.get(node.drawing_id)
        return asset[0] if asset and asset[0].valid else None

    @property
    def canny_styles(self):
        if self._canny_styles is None:
            from .canny_style import CannyStyles
            self._canny_styles=CannyStyles(self)
        return self._canny_styles

    def dependency_values(self,nodes):
        values=[]
        for node in nodes:
            if not node.enabled:continue
            item=(type(node),tuple(uniforms(node).items()))
            if isinstance(node,CannyEdge):
                result=self.canny_result(node)
                item+=(node.drawing_id,result.revision if result else None,node.chain_styles)
            values.append(item)
        return tuple(values)

    def canny_input(self,prefix):
        return self.source_generation,self.dependency_values(prefix)

    def portable_canny_input(self,prefix):
        """File provenance uses content, never context-local generations/handles."""
        nodes=[]
        for node in prefix:
            if not node.enabled:continue
            item={'type':type(node).__name__,'uniforms':list(uniforms(node).items())}
            if isinstance(node,CannyEdge):
                from dataclasses import asdict
                result=self.canny_result(node)
                item.update(drawing=getattr(result,'content_id',None),
                    styles=[asdict(s) for s in node.chain_styles])
            nodes.append(item)
        return json.loads(json.dumps({'source_rgba_sha256':self.source_digest,'prefix':nodes},sort_keys=True))

    def commit_canny(self,node,result):
        pinned=self.pixel_graphs.pin(result)
        try:self.canny_styles.get(node)
        except Exception:pinned.release();raise
        old=self._canny_drawings.get(node.drawing_id)
        self._canny_drawings[node.drawing_id]=(pinned,(result.input_key[0],result.input_key[3]))
        if old:old[0].release()

    def canny_stale(self,node,prefix):
        asset=self._canny_drawings.get(node.drawing_id)
        if not asset:return False
        current=self.canny_input(prefix)
        original=asset[0].input_key[0],asset[0].input_key[3]
        portable=self.portable_canny_input(prefix)
        if portable==getattr(asset[0],'provenance',None) or portable==getattr(asset[0],'acknowledged_provenance',None):return False
        return current!=asset[1] and current!=original

    def keep_canny(self,node,prefix):
        asset=self._canny_drawings.get(node.drawing_id)
        if asset:
            asset[0].acknowledged_provenance=self.portable_canny_input(prefix)
            self._canny_drawings[node.drawing_id]=(asset[0],self.canny_input(prefix))

    def remove_canny(self,drawing_id):
        old=self._canny_drawings.pop(drawing_id,None)
        if old:old[0].release()
        if self._pixel_graphs:self._pixel_graphs.release_node(drawing_id)
        if self._canny_styles:self._canny_styles.release_node(drawing_id)

    def capture_canny(self,nodes):
        from .canny_style import DrawingBinding
        bindings={}
        try:
            for node in nodes:
                if not isinstance(node,CannyEdge) or not node.enabled:continue
                result=self.canny_result(node)
                if result:
                    style=self.canny_styles.get(node)
                    bindings[node.drawing_id]=DrawingBinding(result.clone(),style.retain())
                else:bindings[node.drawing_id]=None
            return bindings
        except Exception:
            for value in bindings.values():
                if value:value.release()
            raise

    def _prepare_stack(self, transforms):
        topology = tuple(type(node) for node in transforms)
        if any(kind not in TRANSFORM_TYPES for kind in topology):
            raise ValueError('Unsupported transform type.')
        if sum(kind is CannyEdge for kind in topology)+1>self.ctx.info['GL_MAX_TEXTURE_IMAGE_UNITS']:
            raise ValueError('This stack exceeds the GPU texture-unit limit for Canny drawings.')
        canny_count=sum(kind is CannyEdge for kind in topology)
        if canny_count:
            if self.ctx.version_code<430:raise ValueError('Canny styled geometry requires OpenGL 4.3.')
            if 3*canny_count>min(self.ctx.info['GL_MAX_FRAGMENT_SHADER_STORAGE_BLOCKS'],self.ctx.info['GL_MAX_SHADER_STORAGE_BUFFER_BINDINGS']):
                raise ValueError('This stack exceeds the fragment storage-buffer limit for Canny drawings.')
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
        slots={index:sum(isinstance(n,CannyEdge) for n in transforms[:index]) for index in range(len(transforms))}
        for index in reversed(range(len(transforms))):
            node_declarations, code = shader_node(index, transforms[index],slots[index])
            declarations.extend(node_declarations)
            steps.append(code)
        fragment = self._fragment_shader.replace('// TRANSFORM_UNIFORMS', '\n'.join(declarations))
        if canny_count:
            fragment=fragment.replace('#version 330','#version 430',1)
            fragment=fragment.replace('// CANNY_MATH',(Path(__file__).with_name('shaders')/'canny_sample_math.glsl').read_text())
        fragment = fragment.replace('// TRANSFORM_STEPS', '\n    '.join(steps))
        program = self.ctx.program(vertex_shader=self._vertex_shader, fragment_shader=fragment)
        try:
            vao = self.ctx.vertex_array(program, [])
            program['source_image'].value = 0
            unit=1
            for i,node in enumerate(transforms):
                if isinstance(node,CannyEdge):program[f'node_{i}_map'].value=unit;unit+=1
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
        if self._pixel_graphs:
            self._pixel_graphs.invalidate_source()
        if self._neighborhood:
            self._neighborhood.invalidate_source()
        if self.texture is not None:
            self.texture.release()
        self.texture = replacement
        self.upload_count += 1
        self.upload_bytes += len(rgba)
        self.source_generation += 1
        digest=hashlib.sha256(bytes(str(tuple(size)),'ascii'));digest.update(rgba)
        self.source_digest = digest.hexdigest()

    def _set(self, name, value):
        if self._uniforms.get(name) != value:
            self.program[name].value = value
            self._uniforms[name] = value
            self.uniform_writes += 1

    def draw(self, target, size, transforms=(), samples=1, checker=False, viewport=None, *, sample_origin=None,canny_bindings=None,sample_region=(0.,0.,1.,1.)):
        if self.texture is None:
            raise RuntimeError('Open an image first.')
        if samples not in range(1, 9):
            raise ValueError('Supersampling must be between 1 and 8 per axis.')
        if self._canny_styles:self._canny_styles.collect()
        self._prepare_stack(transforms)
        target.use()
        self.ctx.viewport = viewport or (0, 0, *size)
        self.ctx.disable(moderngl.BLEND | moderngl.DEPTH_TEST | moderngl.CULL_FACE)
        self.texture.use(0)
        unit=1;slot=0
        for index, node in enumerate(transforms):
            for name, value in uniforms(node).items():
                self._set(f'node_{index}_{name}', value)
            if isinstance(node,CannyEdge):
                result=self.canny_result(node) if canny_bindings is None else canny_bindings.get(node.drawing_id)
                ready=result is not None and result.valid
                self._set(f'node_{index}_ready',ready)
                self._set(f'node_{index}_editor_root',result.editor_root if ready and hasattr(result,'editor_root') else 0)
                if ready:result.texture('cleaned').use(unit)
                else:
                    if self._empty_canny is None:self._empty_canny=self.ctx.texture((1,1),1,b'\0\0\0\0',dtype='u4')
                    self._empty_canny.use(unit)
                if ready:
                    result.buffer('fit_segments').bind_to_storage_buffer(3*slot)
                    result.buffer('geometry_data').bind_to_storage_buffer(3*slot+1)
                    style=result.style if hasattr(result,'style') else self.canny_styles.get(node)
                    style.buffer.bind_to_storage_buffer(3*slot+2)
                    self._set(f'node_{index}_override_count',len(style.key))
                else:
                    if self._empty_geometry is None:self._empty_geometry=self.ctx.buffer(bytes(96))
                    for binding in range(3*slot,3*slot+3):self._empty_geometry.bind_to_storage_buffer(binding)
                    self._set(f'node_{index}_override_count',0)
                slot+=1
                unit+=1
        self._set('output_size', tuple(float(n) for n in size))
        self._set('viewport_origin', tuple(float(n) for n in (sample_origin if sample_origin is not None else self.ctx.viewport[:2])))
        self._set('samples_per_axis', samples)
        self._set('show_checker', checker)
        self._set('sample_region',sample_region)
        self.vao.render(mode=moderngl.TRIANGLES, vertices=3)

    def export_rgba(self, size, transforms=(), samples=1):
        """One output-sized FBO, N*N evaluations/pixel, one final GPU readback."""
        for i,node in enumerate(transforms):
            if isinstance(node,CannyEdge) and node.enabled and self.canny_stale(node,transforms[:i]):
                raise ValueError('Canny Edge drawing has changed input. Choose Generate Edges or Keep current drawing in its controls.')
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

    def draw_canny_stage(self,target,size,result,stage='edges',region=(0.,0.,1.,1.),viewport=None):
        """Internal GPU view of an accepted full-grid stage; no image readback.

        Region is a top-left display crop of already computed full-map data.
        It never runs a cropped detector with missing neighborhoods/connectivity.
        """
        if len(region)!=4 or not (0<=region[0]<region[2]<=1 and 0<=region[1]<region[3]<=1):
            raise ValueError('Diagnostic region must be positive bounds in the unit square.')
        if hasattr(result,'editor_version'):
            return self.editors.review_asset(target,size,result,stage,region,viewport or (0,0,*size))
        if stage.startswith('fit_'):
            return self._draw_fit_review(target,size,result,stage,region,viewport)
        modes={'input':0,'luminance':1,'normalized_luminance':1,'convolution_x':1,'convolution_y':1,
               'gradient_x':2,'gradient_y':3,'gradient':4,'magnitude':5,'classification':6,'edges':7,
               'histogram':8,'contrast_table':9,'constructed':10,'thin':10,'nodes':10,
               'bridges':10,'bristles':10,'cleaned':10,'graph':10,'chains':11,'components':12}
        if stage not in modes:
            raise ValueError('Unknown Canny diagnostic stage.')
        mode=modes[stage]
        texture=result.texture('gradient' if stage.startswith('gradient') else 'chain_ids' if stage=='chains' else stage) if mode not in (8,9) else None
        if self._diagnostic is None:
            shaders=Path(__file__).with_name('shaders')
            program=self.ctx.program(vertex_shader=self._vertex_shader,
                                     fragment_shader=(shaders/'canny_diagnostic.frag').read_text())
            try:vao=self.ctx.vertex_array(program,[])
            except Exception:
                program.release();raise
            program['stage_float'].value=0;program['stage_uint'].value=1
            self._diagnostic=program,vao
        program,vao=self._diagnostic
        target.use();self.ctx.viewport=viewport or (0,0,*size)
        self.ctx.disable(moderngl.BLEND|moderngl.DEPTH_TEST|moderngl.CULL_FACE)
        self.texture.use(0)
        result.texture('edges' if mode<10 else 'cleaned').use(1)
        result.buffer('histogram' if mode<10 else 'geometry_data').bind_to_storage_buffer(0)
        if texture:texture.use(1 if mode>=6 else 0)
        gain=1.
        if mode==1:
            gain=1/255
            if stage.startswith('convolution'):
                from .neighborhood import gaussian_weights
                weights=gaussian_weights(result.settings.radius,result.settings.kernel_width)
                gain/=weights[0]+2*sum(weights[1:])
        program['gain'].value=gain;program['mode'].value=mode
        program['pixel_count'].value=math.prod(result.settings.size)
        program['output_size'].value=size;program['viewport_origin'].value=self.ctx.viewport[:2]
        program['region'].value=(region[0],1-region[3],region[2],1-region[1])
        vao.render(mode=moderngl.TRIANGLES,vertices=3)

    def _draw_fit_review(self,target,size,result,stage,region,viewport):
        if stage not in ('fit_lines','fit_curves','fit_controls','fit_compare'):
            raise ValueError('Unknown fitting review stage.')
        if 'fit_segments' not in result.buffers:return
        if stage=='fit_compare':self.draw_canny_stage(target,size,result,'chains',region,viewport)
        else:
            target.use();self.ctx.viewport=viewport or (0,0,*size)
            self.ctx.clear(.035,.045,.055,1.,viewport=self.ctx.viewport)
        if self._fit_review is None:
            shaders=Path(__file__).with_name('shaders')
            p=self.ctx.program(vertex_shader=(shaders/'canny_fit_review.vert').read_text(),
                fragment_shader=(shaders/'canny_fit_review.frag').read_text())
            try:v=self.ctx.vertex_array(p,[])
            except Exception:p.release();raise
            self._fit_review=p,v
        p,v=self._fit_review
        self.ctx.disable(moderngl.BLEND|moderngl.DEPTH_TEST|moderngl.CULL_FACE)
        p['output_size'].value=size;p['aspect'].value=result.settings.size[0]/result.settings.size[1]
        p['region'].value=(region[0],1-region[3],region[2],1-region[1])
        result.buffer('line_segments' if stage=='fit_lines' else 'fit_segments').bind_to_storage_buffer(0)
        n=result.statistics['fit_lines' if stage=='fit_lines' else 'fit_segments']
        if not n:return
        if stage=='fit_controls':
            p['mode'].value=1;v.render(mode=moderngl.TRIANGLES,vertices=12,instances=n)
        p['mode'].value=0;v.render(mode=moderngl.TRIANGLES,vertices=288,instances=n)
        p['mode'].value=2;v.render(mode=moderngl.TRIANGLES,vertices=18,instances=n)

    def release(self):
        for result,_ in self._canny_drawings.values():result.release()
        self._canny_drawings.clear()
        if self._editors:self._editors.release(release_arena=False)
        # Neighborhood shutdown releases pinned upstream style versions first.
        if self._empty_canny:self._empty_canny.release();self._empty_canny=None
        if self._diagnostic:
            program,vao=self._diagnostic
            vao.release();program.release();self._diagnostic=None
        if self._fit_review:
            p,v=self._fit_review;v.release();p.release();self._fit_review=None
        if self._pixel_graphs:
            self._pixel_graphs.release()
        if self._neighborhood:
            self._neighborhood.release()
        if self._canny_styles:self._canny_styles.release()
        # Pending input jobs can pin authored component ranges. Drain their
        # owners before releasing the shared arena and its retirement fences.
        if self._editors:self._editors.arena.release()
        if self._empty_geometry:self._empty_geometry.release();self._empty_geometry=None
        if self.texture is not None:
            self.texture.release()
            self.texture = None
        for program,vao,_ in self._pipelines.values():
            vao.release()
            program.release()
        self._pipelines.clear()
