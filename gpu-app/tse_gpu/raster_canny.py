"""Complete GPU raster Canny; shares step 1 ownership, jobs and upstream sampling."""
from dataclasses import dataclass
import math
import struct
import moderngl
from .neighborhood import NeighborhoodSettings, NeighborhoodJob, _Plane, f32
from .gl_compute import ComputeUnavailable


def threshold(value):
    return math.floor(f32(f32(f32(value)/100)*100)+.5)


@dataclass(frozen=True)
class CannySettings(NeighborhoodSettings):
    contrast_normalized: bool = False
    low_threshold: float = 1.
    high_threshold: float = 1.
    max_connectivity_rounds: int = 128

    def __post_init__(self):
        super().__post_init__()
        if type(self.contrast_normalized) is not bool:
            raise ValueError('Contrast normalization must be a boolean.')
        for value in (self.low_threshold,self.high_threshold):
            if not math.isfinite(value) or not 0 <= value <= 100:
                raise ValueError('Canny thresholds must be between 0 and 100.')
        if type(self.max_connectivity_rounds) is not int or not 1 <= self.max_connectivity_rounds <= 4096:
            raise ValueError('Connectivity round limit must be between 1 and 4096.')


def plan(settings, input_key):
    n = math.prod(settings.size)
    raster = isinstance(settings,CannySettings)
    normalization = input_key, settings.contrast_normalized if raster else False
    convolution = normalization,f32(settings.radius),settings.kernel_width
    keys = dict(input=input_key,luminance=input_key,normalization=normalization,convolution=convolution)
    groups = dict(input='input',luminance='luminance',convolution_x='convolution',convolution_y='convolution')
    sizes = {name:4*n for name in groups}
    if not raster:
        return keys,groups,sizes,64,(type(settings),convolution)
    classification = convolution,threshold(settings.low_threshold),threshold(settings.high_threshold)
    keys.update(histogram_clear=input_key,histogram=input_key,contrast_table=input_key,
                gradient=convolution,suppression=convolution,classification=classification,
                components_init=classification,connectivity=classification,
                strong_components=classification,edges=classification)
    groups.update(normalized_luminance='normalization',gradient='gradient',magnitude='suppression',
                  classification='classification',edges='edges',histogram='contrast_table')
    sizes.update(normalized_luminance=4*n,gradient=8*n,magnitude=4*n,classification=4*n,edges=4*n,histogram=2048)
    # Parent + strong flag for every pixel, a 16-byte convergence record, kernel.
    return keys,groups,sizes,8*n+16+128,(type(settings),classification,settings.max_connectivity_rounds)


class _Buffer:
    def __init__(self,owner,size):
        self.owner,self.bytes,self.refs = owner,size,1
        self.buffer = owner.ctx.buffer(reserve=size)
        owner._account(size)

    def retain(self):
        self.refs += 1
        return self

    def release(self):
        self.refs -= 1
        if self.refs == 0:
            self.buffer.release()
            self.owner.counters.allocated_bytes -= self.bytes


class CannyRasterJob(NeighborhoodJob):
    stages = ('input','luminance','histogram_clear','histogram','contrast_table','normalization',
              'convolution','gradient','suppression','classification','components_init',
              'connectivity','strong_components','edges')

    @staticmethod
    def check_support(owner,settings):
        caps = owner.renderer.compute_capabilities
        limits = caps.limits
        if (limits['GL_MAX_SHADER_STORAGE_BUFFER_BINDINGS'] < 3 or
                limits['GL_MAX_COMPUTE_SHADER_STORAGE_BLOCKS'] < 3 or
                limits['GL_MAX_COMPUTE_TEXTURE_IMAGE_UNITS'] < 2 or
                owner.ctx.info['GL_MAX_FRAGMENT_SHADER_STORAGE_BLOCKS'] < 1 or
                limits['GL_MAX_SHADER_STORAGE_BLOCK_SIZE'] < max(2048,8*math.prod(settings.size))):
            raise ComputeUnavailable('Raster Canny working grid exceeds the device SSBO limits.')
        for fmt in (0x8230,0x8236):  # RG32F gradients / R32UI classification and edges
            if any(owner.gl.format_support(fmt,p) in (0,0x826F) for p in (0x82A4,0x82A5)):
                raise ComputeUnavailable('Raster Canny requires RG32F and R32UI image support.')
        if owner.ctx.error != 'GL_NO_ERROR':
            raise ComputeUnavailable('Raster Canny format query failed.')

    def __init__(self,owner,node_id,generation,prefix,settings,input_key,key,reuse):
        self.scratch,self.round_fence = {},None
        self.rounds,self.cc_phase,self.cc_tile = 0,'reset',0
        super().__init__(owner,node_id,generation,prefix,settings,input_key,key,
                         {k:v for k,v in reuse.items() if k in ('input','luminance','convolution_x','convolution_y')})
        try:
            for name,components,dtype in (('normalized_luminance',1,'f4'),('gradient',2,'f4'),
                                           ('magnitude',1,'f4'),('classification',1,'u4'),('edges',1,'u4')):
                self.planes[name] = reuse[name].retain() if name in reuse else _Plane(owner,settings.size,components,dtype)
            self.buffers['histogram'] = reuse['histogram'].retain() if 'histogram' in reuse else _Buffer(owner,2048)
            self.scratch['nodes'] = _Buffer(owner,8*math.prod(settings.size))
            self.scratch['status'] = _Buffer(owner,16)
            # Keep the first 16 floats identical to the step 1 kernel layout.
            radius = f32(settings.radius)
            sigma2 = f32(f32(2*radius)*radius)
            diff = [f32(f32(math.exp(f32(-f32((i+.5)**2)/sigma2)))-
                        f32(math.exp(f32(-f32((i-.5)**2)/sigma2)))) for i in range(len(self.weights))]
            self.kernel.release()
            owner.counters.allocated_bytes -= self.kernel_bytes
            self.kernel = None
            self.kernel_bytes = 0
            self.kernel = owner.ctx.buffer(struct.pack('32f',*self.weights,*([0.]*(16-len(self.weights))),
                                                       *diff,*([0.]*(16-len(diff)))))
            self.kernel_bytes = 128
            owner._account(128)
            owner.counters.kernel_upload_bytes += 128
        except Exception:
            self._dispose()
            raise

    def _dispose(self,planes=True):
        if self.round_fence:
            self.owner.gl.delete_fence(self.round_fence)
            self.round_fence = None
        for value in self.scratch.values():
            value.release()
        self.scratch.clear()
        if planes:
            for value in getattr(self,'buffers',{}).values():
                value.release()
            self.buffers.clear()
        super()._dispose(planes)

    @property
    def stage_name(self):
        name = super().stage_name
        return f'connectivity (round {self.rounds+1})' if name == 'connectivity' else name

    def _submit(self):
        while self.stage < len(self.stages) and self.stages[self.stage] in self.done:
            self.stage += 1
        name = self.stages[self.stage] if self.stage < len(self.stages) else None
        if name == 'connectivity':
            return self._connectivity()
        if name in ('histogram_clear','contrast_table'):
            self.submitted = True
            self._dispatch(name,0,0,(1,1))
            self._barrier()
            self.owner.counters.dispatches += 1
            self._finish_stage()
            return True
        return super()._submit()

    def _dispatch(self,name,x,y,extent):
        if name in ('input','luminance'):
            return super()._dispatch(name,x,y,extent)
        programs = self.owner.canny_programs
        if name in ('histogram_clear','histogram'):
            p = programs['histogram']
            self.buffers['histogram'].buffer.bind_to_storage_buffer(0)
            self.planes['luminance'].texture.use(0)
            p['clear_only'].value = name == 'histogram_clear'
        elif name == 'contrast_table':
            p = programs['contrast_table']
            self.buffers['histogram'].buffer.bind_to_storage_buffer(0)
            p['pixel_count'].value = math.prod(self.settings.size)
            p.run(1,1)
            return
        elif name == 'normalization':
            p = programs['normalize']
            self.planes['luminance'].texture.use(0)
            self.planes['normalized_luminance'].texture.bind_to_image(0,read=False)
            self.buffers['histogram'].buffer.bind_to_storage_buffer(0)
            p['enabled'].value = self.settings.contrast_normalized
        elif name == 'convolution':
            p = self.owner.convolution
            self.planes['normalized_luminance'].texture.use(0)
            self.planes['convolution_x'].texture.bind_to_image(0,read=False)
            self.planes['convolution_y'].texture.bind_to_image(1,read=False)
            self.kernel.bind_to_storage_buffer(0)
            p['kernel_count'].value = len(self.weights)
        elif name == 'gradient':
            p = programs['gradient']
            p['convolution_x'].value,p['convolution_y'].value = 0,1
            self.planes['convolution_x'].texture.use(0)
            self.planes['convolution_y'].texture.use(1)
            self.planes['gradient'].texture.bind_to_image(0,read=False)
            self.kernel.bind_to_storage_buffer(0)
            p['kernel_count'].value = len(self.weights)
        elif name == 'suppression':
            p = programs['suppression']
            self.planes['gradient'].texture.use(0)
            self.planes['magnitude'].texture.bind_to_image(0,read=False)
            p['kernel_count'].value = len(self.weights)
        elif name == 'classification':
            p = programs['classify']
            self.planes['magnitude'].texture.use(0)
            self.planes['classification'].texture.bind_to_image(0,read=False)
            p['low_threshold'].value = threshold(self.settings.low_threshold)
            p['high_threshold'].value = threshold(self.settings.high_threshold)
        else:
            p = self._components_program()
            p['mode'].value = dict(components_init=5,strong_components=3,edges=4)[name]
        p['tile_origin'].value,p['tile_extent'].value = (x,y),extent
        p.run((extent[0]+7)//8,(extent[1]+7)//8)

    def _components_program(self):
        p = self.owner.canny_programs['components']
        self.planes['classification'].texture.use(0)
        self.planes['edges'].texture.bind_to_image(0,read=False)
        self.scratch['nodes'].buffer.bind_to_storage_buffer(1)
        self.scratch['status'].buffer.bind_to_storage_buffer(2)
        return p

    def _connectivity(self):
        if self.cc_phase == 'wait':
            if not self.owner.gl.ready(self.round_fence):
                return False
            self.owner.gl.delete_fence(self.round_fence)
            self.round_fence = None
            changed, = struct.unpack('I',self.scratch['status'].buffer.read(size=4))
            self.owner.counters.status_reads += 1
            self.owner.counters.status_read_bytes += 4
            self.rounds += 1
            self.owner.counters.connectivity_rounds += 1
            if changed == 0:
                self._finish_stage()
                return False
            if self.rounds >= self.settings.max_connectivity_rounds:
                raise RuntimeError('Canny connectivity did not converge within the round limit; no edge map was published.')
            self.cc_phase = 'reset'
        p = self._components_program()
        if self.cc_phase == 'reset':
            p['mode'].value = 0
            p['tile_origin'].value,p['tile_extent'].value = (0,0),(1,1)
            p.run(1,1)
            self.cc_phase = 'union'
        else:
            w,h = self.settings.size
            cols = (w+255)//256
            x,y = self.cc_tile%cols*256,self.cc_tile//cols*256
            extent = min(256,w-x),min(256,h-y)
            p['mode'].value = 1 if self.cc_phase == 'union' else 2
            p['tile_origin'].value,p['tile_extent'].value = (x,y),extent
            p.run((extent[0]+7)//8,(extent[1]+7)//8)
            self.cc_tile += 1
            if self.cc_tile == self.tile_count:
                self.cc_tile = 0
                if self.cc_phase == 'union':
                    self.cc_phase = 'compress'
                else:
                    self.cc_phase = 'wait'
        self._barrier()
        self.owner.counters.dispatches += 1
        if self.cc_phase == 'wait':
            self.owner.ctx.memory_barrier(moderngl.BUFFER_UPDATE_BARRIER_BIT)
            self.round_fence = self.owner.gl.fence()
        return True
