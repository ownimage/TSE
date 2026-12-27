"""GPU topology cleanup, compaction and bounded ordered-chain traversal.

The ordered cleanup is a continuation of the legacy recursive mutations. No
pixel, parent, worklist, chain or checkpoint payload is inspected by Python.
"""
from dataclasses import dataclass,fields
from pathlib import Path
from types import MappingProxyType,SimpleNamespace
import math
import struct
import moderngl
from uuid import uuid4
from .raster_canny import CannySettings,_Buffer
from .neighborhood import NeighborhoodResult,_Plane
from .gl_compute import ComputeUnavailable


@dataclass(frozen=True)
class GraphSettings(CannySettings):
    # New detector masks need ordered insertion; materialized map fixtures enter
    # at the reset/cleanup boundary with this false.
    legacy_build: bool = True
    max_graph_batches: int = 16384
    line_tolerance: float = 1.2
    curve_preference: float = 1.2
    max_fit_batches: int = 262144

    def __post_init__(self):
        super().__post_init__()
        if type(self.legacy_build) is not bool:raise ValueError('Legacy construction must be a boolean.')
        if type(self.max_graph_batches) is not int or not 1<=self.max_graph_batches<=1_000_000:
            raise ValueError('Graph work limit must be between 1 and 1000000 batches.')
        for name,low,high in (('line_tolerance',.1,10),('curve_preference',.1,100)):
            if not math.isfinite(getattr(self,name)) or not low<=getattr(self,name)<=high:
                raise ValueError(f'{name} must be between {low} and {high}.')
        if type(self.max_fit_batches) is not int or not 1<=self.max_fit_batches<=1_000_000:
            raise ValueError('Fit work limit must be between 1 and 1000000 batches.')

    def raster_settings(self):
        return CannySettings(**{f.name:getattr(self,f.name) for f in fields(CannySettings)})


@dataclass
class GraphCounters:
    dispatches: int = 0
    status_reads: int = 0
    status_read_bytes: int = 0
    shader_builds: int = 0
    builds: int = 0
    cache_hits: int = 0
    cancellations: int = 0
    fit_dispatches: int = 0
    refits: int = 0
    line_builds: int = 0
    curve_builds: int = 0


class GraphResult(NeighborhoodResult):
    """An accepted version. Checkpoints retain these exact immutable GPU records."""
    def __init__(self,owner,job):
        super().__init__(job.settings,job.raster_job.result.input_key,job.key,job.planes,
                         {'raster':job.raster_job.generation,'graph':job.generation},buffers=job.buffers)
        self.owner=owner
        self.statistics=MappingProxyType(dict(job.statistics))
        self.revision=job.generation
        self.content_id=uuid4().hex
        self.provenance=job.provenance

    def clone(self):
        if not self.valid:raise ValueError('The graph version was released.')
        clone=object.__new__(GraphResult)
        clone.__dict__=dict(self.__dict__)
        clone.planes={k:v.retain() for k,v in self.planes.items()}
        clone.buffers={k:v.retain() for k,v in self.buffers.items()}
        clone.revisions=dict(self.revisions)
        return clone

    def release(self):
        super().release()
        self.owner.checkpoints[:]=[p for p in self.owner.checkpoints if p is not self]


class GraphJob:
    def __init__(self,owner,node_id,generation,prefix,settings,raster_job,reuse=None,authored=False):
        self.owner,self.node_id,self.generation=owner,node_id,generation
        self.prefix,self.settings,self.raster_job=prefix,settings,raster_job
        self.provenance=owner.renderer.portable_canny_input(prefix)
        self.graph_key=('pixel-graph-v1',raster_job.key,settings.legacy_build,settings.max_graph_batches)
        self.key=(self.graph_key,'fit-v2',settings.line_tolerance,settings.curve_preference,settings.max_fit_batches)
        self.status,self.error,self.result='pending','',None
        self.planes,self.buffers,self.scratch={},{},{}
        self.fence,self.submitted=None,False
        self.statistics={}
        self.stage_name='Raster detector'
        self.stage_fraction=0.
        self.batches=0
        self.fit_batches=0
        self.bindings,self.samplers,self.images,self.uniform_values={},{},{},{}
        self.reuse=reuse.clone() if reuse else None
        self.authored=authored
        self.iterator=self._run()

    @property
    def progress(self):
        if self.status=='ready':return 1.
        if not self.planes:return .4*self.raster_job.progress
        return .4+.6*self.stage_fraction

    def cancel(self):self.owner.cancel(self)

    def _reserve(self,size):
        self.owner.reserve(size)

    def _buffer(self,name,size,persistent=False):
        size=max(16,size);self._reserve(size)
        value=_Buffer(self.owner.raster,size)
        (self.buffers if persistent else self.scratch)[name]=value
        return value.buffer

    def _plane(self,name):
        self._reserve(4*math.prod(self.settings.size))
        value=_Plane(self.owner.raster,self.settings.size,1,'u4');self.planes[name]=value
        return value.texture

    def _dispose(self,published=False):
        if self.fence:self.owner.gl.delete_fence(self.fence);self.fence=None
        for value in self.scratch.values():value.release()
        self.scratch.clear()
        if getattr(self,'authored_constraints',None):self.authored_constraints.release();self.authored_constraints=None
        if self.reuse:self.reuse.release();self.reuse=None
        if not published:
            for value in self.planes.values():value.release()
            for value in self.buffers.values():value.release()
            self.planes.clear();self.buffers.clear()

    def _bind(self,**bindings):
        for location,name in bindings.items():
            self.bindings[int(location[1:])]=(self.scratch.get(name) or self.buffers[name]).buffer

    def _set(self,p,**values):self.uniform_values.setdefault(p.glo,{}).update(values)

    def _sample(self,location,texture):self.samplers[location]=texture

    def _image(self,location,texture,read=True):self.images[location]=(texture,read)

    def _dispatch(self,p,groups=1):
        # Paint and other jobs use this context between every yielded dispatch.
        for location,buffer in self.bindings.items():buffer.bind_to_storage_buffer(location)
        for location,texture in self.samplers.items():texture.use(location)
        for location,(texture,read) in self.images.items():texture.bind_to_image(location,read=read)
        for name,value in self.uniform_values.get(p.glo,{}).items():p[name].value=value
        p.run(groups)
        self.owner.ctx.memory_barrier(moderngl.SHADER_STORAGE_BARRIER_BIT |
            moderngl.SHADER_IMAGE_ACCESS_BARRIER_BIT | moderngl.TEXTURE_FETCH_BARRIER_BIT)
        self.owner.counters.dispatches+=1;self.submitted=True;self.batches+=1
        fitting=self.stage_name.startswith('Fitting')
        if fitting:self.fit_batches+=1
        if ((self.fit_batches>self.settings.max_fit_batches) if fitting else
                (self.batches>self.settings.max_graph_batches)):
            stage='GPU fitting' if fitting else 'Pixel graph'
            raise RuntimeError(f'{stage} work limit reached; the previous accepted drawing is retained.')

    def _linear(self,p,count,**values):
        self._set(p,**values,count=count)
        for base in range(0,count,65536):
            self._set(p,base=base);self._dispatch(p,(min(65536,count-base)+255)//256);yield True

    def _wait(self,buffer,count,offset=0):
        self.owner.ctx.memory_barrier(moderngl.BUFFER_UPDATE_BARRIER_BIT)
        self.fence=self.owner.gl.fence()
        while not self.owner.gl.ready(self.fence):yield False
        self.owner.gl.delete_fence(self.fence);self.fence=None
        if not count:return ()
        data=buffer.read(size=4*count,offset=offset)
        self.owner.counters.status_reads+=1;self.owner.counters.status_read_bytes+=len(data)
        return struct.unpack(f'{count}I',data)

    def _ensure_scan(self,count):
        capacity=self.scratch['scan_values'].bytes//8
        if count>capacity:
            # Keep old allocations charged until completion; commands may use them.
            for name in ('scan_values','scan_prefix'):
                self.scratch[name+f'_old_{self.batches}']=self.scratch.pop(name)
                self._buffer(name,count*8)

    def _scan(self,count):
        if not count:return (0,0)
        if count>self.scratch['scan_values'].bytes//8:raise RuntimeError('Graph scan input capacity exceeded.')
        p=self.owner.programs['scan'];levels=[];src=self.scratch['scan_values'].buffer;n=count
        level=0
        while True:
            groups=(n+255)//256
            out=self.scratch['scan_prefix'].buffer if level==0 else self._buffer(f'scan_out_{self.batches}_{level}',n*8)
            totals=self._buffer(f'scan_total_{self.batches}_{level}',groups*8)
            levels.append((n,out,totals));self.bindings.update({0:src,1:out,2:totals})
            self._set(p,count=n,add_blocks=False)
            for first in range(0,groups,256):
                self._set(p,group_origin=first);self._dispatch(p,min(256,groups-first));yield True
            if groups==1:break
            src=totals;n=groups;level+=1
        for level in range(len(levels)-2,-1,-1):
            n,out,_=levels[level];parent=levels[level+1][1]
            self.bindings.update({0:parent,1:out})
            self._set(p,count=n,add_blocks=True);groups=(n+255)//256
            for first in range(0,groups,256):
                self._set(p,group_origin=first);self._dispatch(p,min(256,groups-first));yield True
        return (yield from self._wait(levels[-1][2],2))

    def _map(self,mode,output=None,reference=None):
        p=self.owner.programs['map']
        self._bind(b0='flags',b1='scan_values',b2='state',b3='marks',b4='work')
        self._set(p,input_edges=0,reference_map=1,construct=self.settings.legacy_build)
        self._sample(0,self.planes['edges'].texture)
        self._sample(1,self.planes[reference or 'edges'].texture)
        if output:self._image(0,self.planes[output].texture,read=False)
        yield from self._linear(p,math.prod(self.settings.size),mode=mode,size=self.settings.size)

    def _walker(self,mode):
        p=self.owner.programs['cleanup']
        self._bind(b0='flags',b1='state',b2='work',b3='stack',b4='marks')
        self._set(p,size=self.settings.size,count=self.statistics['input_pixels'],mode=0)
        self._dispatch(p);yield True
        self._set(p,mode=mode)
        while True:
            self._dispatch(p);yield True
            state=yield from self._wait(self.scratch['state'].buffer,5)
            if state[4]:raise RuntimeError(f'Pixel cleanup stack capacity exceeded ({state[4]}).')
            if state[2]:break

    def _components(self):
        p=self.owner.programs['components'];n=math.prod(self.settings.size)
        self._bind(b0='flags',b1='parents',b2='state')
        self._image(0,self.planes['components'].texture,read=False)
        yield from self._linear(p,n,mode=1,size=self.settings.size)
        for round_index in range(self.settings.max_connectivity_rounds):
            yield from self._linear(p,1,mode=0)
            yield from self._linear(p,n,mode=2)
            yield from self._linear(p,n,mode=3)
            changed,=yield from self._wait(self.scratch['state'].buffer,1,32)
            if changed==0:break
        else:raise RuntimeError('Pixel graph components did not converge; no partial graph was published.')
        self.statistics['component_rounds']=round_index+1
        yield from self._linear(p,n,mode=4)
        yield from self._linear(p,n,mode=5)

    def _bristle_order(self):
        # Java's captured node map visits hash buckets. Define ties by pixel key
        # so GPU scheduling cannot choose a different bristle in the same pair.
        yield from self._map(8)
        _,nodes=yield from self._scan(math.prod(self.settings.size))
        buckets=16
        while nodes>3*buckets//4:buckets*=2
        count=self.statistics['input_pixels'];capacity=1<<max(0,(count-1).bit_length())
        self._buffer('bristle_order',capacity*8)
        p=self.owner.programs['order'];self._bind(b0='flags',b1='work',b2='bristle_order')
        yield from self._linear(p,capacity,mode=0,active_count=count,buckets=buckets,size=self.settings.size,stride=0,span=0)
        span=2
        while span<=capacity:
            stride=span//2
            while stride:
                yield from self._linear(p,capacity,mode=1,stride=stride,span=span)
                stride//=2
            span*=2
        yield from self._linear(p,count,mode=2)

    def _chains(self,mode,count):
        p=self.owner.programs['chains']
        self._bind(b0='pixels',b1='nodes',b2='tasks',b3='refs',b4='scan_values',b5='state',b6='scan_prefix')
        self._sample(0,self.planes['pixel_rank'].texture);self._set(p,pixel_rank=0)
        yield from self._linear(p,count,mode=mode,size=self.settings.size,active_count=self.statistics['active_pixels'])

    def _chain_fill(self,mode,count):
        p=self.owner.programs['chain_fill']
        self._bind(b0='pixels',b1='tasks',b2='refs',b3='scan_prefix',b4='chains',b5='chain_pixels',b6='state')
        self._sample(0,self.planes['pixel_rank'].texture);self._set(p,pixel_rank=0)
        self._image(0,self.planes['chain_ids'].texture)
        yield from self._linear(p,count,mode=mode,size=self.settings.size,pixel_capacity=self.statistics['ordered_pixels'])

    def _trace(self,fill=False):
        count=self.statistics['seeds']
        while count:
            yield from self._chains(0,1)
            if fill:yield from self._chain_fill(2,count)
            else:yield from self._chains(2,count)
            state=yield from self._wait(self.scratch['state'].buffer,6,16)
            if state[0]:raise RuntimeError(f'Invalid GPU chain topology/capacity ({state[0]}).')
            if state[5]==0:break

    def _run(self):
        if self.reuse:
            self.planes={k:v.retain() for k,v in self.reuse.planes.items()}
            self.buffers={k:v.retain() for k,v in self.reuse.buffers.items() if not k.startswith(('fit_','line_','geometry_'))}
            self.statistics={k:v for k,v in self.reuse.statistics.items() if not k.startswith('fit_')}
        else:
            yield from self._graph()
        from .curve_fitting import fit_graph
        yield from fit_graph(self)
        from .geometry_index import build_geometry_index
        yield from build_geometry_index(self)

    def _graph(self):
        while self.raster_job.status in ('pending','waiting'):yield False
        if self.raster_job.status!='ready':raise RuntimeError(self.raster_job.error or 'Raster generation was cancelled.')
        raster=self.raster_job.result
        self.planes={k:v.retain() for k,v in raster.planes.items()}
        self.buffers={k:v.retain() for k,v in raster.buffers.items()}
        n=math.prod(self.settings.size)
        names=('cleaned','graph','pixel_rank','components','chain_ids') if self.authored else (
            'constructed','thin','nodes','bridges','bristles','cleaned','graph','pixel_rank','components','chain_ids')
        for name in names:self._plane(name)
        for name,size in (('flags',4*n),('marks',4*n),('parents',8*n),('state',64),('scan_values',8*n),('scan_prefix',8*n),('work',16)):
            self._buffer(name,size)
        self.stage_name='Compacting detector pixels';self.stage_fraction=.03
        yield from self._map(0)
        active,_=yield from self._scan(n);self.statistics['input_pixels']=active
        if self.authored:
            # Pixel tools already execute ordered local setEdge/thin mutations.
            # Retrace their materialized map without running generation cleanup
            # again or deleting explicitly authored isolated pixels.
            yield from self._map(3,reference='edges');yield from self._map(2,'cleaned')
        else:
            self.scratch['empty_work']=self.scratch.pop('work')
            self._buffer('work',4*active);self._buffer('stack',8*active)
            p=self.owner.programs['map']
            self._bind(b0='flags',b1='scan_prefix',b2='state',b3='marks',b4='work')
            yield from self._linear(p,n,mode=1,size=self.settings.size)
            if self.settings.legacy_build:
                self.stage_name='Constructing legacy pixel map'
                yield from self._walker(5)
            yield from self._map(2,'constructed');yield from self._map(9)
            self.stage_name='Thinning';self.stage_fraction=.1
            yield from self._walker(1);yield from self._map(2,'thin')
            self.stage_name='Classifying nodes';self.stage_fraction=.2
            yield from self._map(3,reference='thin');yield from self._map(2,'nodes')
            self.stage_name='Removing bridges';self.stage_fraction=.3
            yield from self._map(4,reference='nodes');yield from self._walker(2)
            yield from self._map(2,'bridges');yield from self._map(5,reference='bridges');yield from self._map(2,'bridges')
            self.stage_name='Removing bristles';self.stage_fraction=.4
            yield from self._bristle_order()
            yield from self._walker(3);yield from self._walker(4);yield from self._map(2,'bristles')
            self.stage_name='Removing lone nodes';self.stage_fraction=.45
            yield from self._map(6,reference='bristles');yield from self._map(2,'cleaned')
        yield from self._map(7,reference='cleaned')
        self.stage_name='Labelling components and loops';self.stage_fraction=.5
        yield from self._components();yield from self._map(2,'graph')
        self.stage_name='Compacting graph';self.stage_fraction=.6
        yield from self._map(8)
        active,nodes=yield from self._scan(n)
        self.statistics.update(active_pixels=active,nodes=nodes)
        self._buffer('pixels',16*active,True);self._buffer('nodes',16*nodes,True)
        p=self.owner.programs['pack']
        self._bind(b0='flags',b1='scan_prefix',b2='pixels',b3='nodes',b4='scan_values',b5='state')
        self._sample(0,self.planes['components'].texture);self._set(p,components=0)
        self._image(0,self.planes['pixel_rank'].texture,read=False)
        yield from self._linear(p,n,size=self.settings.size)
        seeds,_=yield from self._scan(nodes);self.statistics['seeds']=seeds
        self._buffer('tasks',32*seeds);self._buffer('refs',64*nodes)
        self.stage_name='Tracing ordered chains';self.stage_fraction=.7
        yield from self._chains(1,nodes);yield from self._trace()
        self._ensure_scan(seeds)
        yield from self._chains(3,seeds)
        chains,pixels=yield from self._scan(seeds)
        if seeds!=2*chains:raise RuntimeError('Chain orientation invariant failed; no partial graph was published.')
        self.statistics.update(chains=chains,ordered_pixels=pixels)
        self._buffer('chains',32*chains,True);self._buffer('chain_pixels',4*pixels,True);self._buffer('node_chains',8*seeds,True)
        self.stage_name='Writing chain ranges';self.stage_fraction=.85
        yield from self._chain_fill(0,n);yield from self._chain_fill(1,seeds);yield from self._trace(fill=True)
        p=self.owner.programs['adjacency']
        self._bind(b0='nodes',b1='refs',b2='node_chains',b3='state')
        yield from self._linear(p,nodes,chain_count=chains)
        state=yield from self._wait(self.scratch['state'].buffer,16)
        if state[4]:raise RuntimeError(f'Invalid GPU graph output ({state[4]}).')
        self.statistics.update(node_contacts=state[10],structural_nodes=state[11],cleanup_events=state[5])
        self.stage_fraction=.9


class PixelGraphs:
    def __init__(self,renderer):
        self.renderer,self.ctx=renderer,renderer.ctx
        self.raster=renderer.neighborhood;self.gl=self.raster.gl
        caps=renderer.compute_capabilities.limits
        if (caps['GL_MAX_COMPUTE_WORK_GROUP_INVOCATIONS']<256 or caps['GL_MAX_COMPUTE_WORK_GROUP_SIZE'][0]<256
                or caps['GL_MAX_SHADER_STORAGE_BUFFER_BINDINGS']<8 or caps['GL_MAX_COMPUTE_SHADER_STORAGE_BLOCKS']<8):
            raise ComputeUnavailable('Pixel graphs and fitting require 256-thread workgroups and eight SSBO bindings/blocks.')
        if self.ctx.info.get('GL_MAX_VERTEX_SHADER_STORAGE_BLOCKS',0)<1:
            raise ComputeUnavailable('Fitted geometry review requires one vertex-stage SSBO block.')
        if self.ctx.info.get('GL_MAX_FRAGMENT_SHADER_STORAGE_BLOCKS',0)<3:
            raise ComputeUnavailable('Styled Canny sampling requires three fragment-stage SSBO blocks.')
        self.counters=GraphCounters();self.programs={};self.entries={};self.retired=[];self.checkpoints=[]
        self.generation=0;self.closed=False;self.round_robin=0
        try:
            for name in ('scan','cleanup','map','components','pack','chains','chain_fill','adjacency','order','fit','fit_pack','fit_merge','fit_merge_fill','geometry_index'):
                filename=f'canny_{name}.glsl' if name=='geometry_index' else f'canny_graph_{name}.glsl'
                source=(Path(__file__).with_name('shaders')/filename).read_text()
                if name=='fit':source=source.replace('// FIT_MATH',(Path(__file__).with_name('shaders')/'canny_fit_math.glsl').read_text())
                self.programs[name]=self.ctx.compute_shader(source);self.counters.shader_builds+=1
        except Exception:
            for p in self.programs.values():p.release()
            raise

    def reserve(self,size):
        if size>self.renderer.compute_capabilities.limits['GL_MAX_SHADER_STORAGE_BLOCK_SIZE']:
            raise ValueError('Pixel graph buffer exceeds the GPU storage-block limit.')
        if self.raster.counters.allocated_bytes+size>self.raster.memory_budget:
            raise ValueError('Pixel graph memory budget exceeded; reduce the working dimensions or release a retained checkpoint.')

    def request(self,node_id,prefix,settings):
        if self.closed:raise RuntimeError('Pixel graph resources were released.')
        if not isinstance(settings,GraphSettings):raise ValueError('GraphSettings are required.')
        raster=self.raster.request('graph:'+node_id,prefix,settings.raster_settings())
        graph_key=('pixel-graph-v1',raster.key,settings.legacy_build,settings.max_graph_batches)
        key=(graph_key,'fit-v2',settings.line_tolerance,settings.curve_preference,settings.max_fit_batches)
        entry=self.entries.setdefault(node_id,SimpleNamespace(pending=None,result=None,completed=None))
        if entry.pending and entry.pending.key==key:return entry.pending
        if entry.result and entry.result.key==key:
            if entry.pending:self.cancel(entry.pending)
            self.counters.cache_hits+=1;return entry.completed
        if entry.pending:self.cancel(entry.pending,cancel_raster=False)
        self.generation+=1
        reuse=entry.result if entry.result and entry.result.key[0]==graph_key else None
        job=GraphJob(self,node_id,self.generation,tuple(prefix),settings,raster,reuse)
        if reuse:self.counters.refits+=1
        entry.pending=job;return job

    def checkpoint(self,node_id):
        entry=self.entries.get(node_id)
        if not entry or not entry.result:return None
        return self.pin(entry.result)

    def pin(self,result):
        if self.closed or not result.valid or result.owner is not self:
            raise ValueError('Graph version is unavailable in this context.')
        version=result.clone();self.checkpoints.append(version);return version

    def restore(self,node_id,checkpoint):
        if checkpoint is not None and (not checkpoint.valid or checkpoint.owner is not self):
            raise ValueError('Checkpoint belongs to a different context or was released.')
        restored=checkpoint.clone() if checkpoint else None
        entry=self.entries.setdefault(node_id,SimpleNamespace(pending=None,result=None,completed=None))
        if entry.pending:self.cancel(entry.pending)
        if entry.result:entry.result.release()
        entry.result=restored
        entry.completed=SimpleNamespace(status='ready',result=entry.result,key=entry.result.key,
            progress=1.,stage_name='Restored checkpoint') if checkpoint else None
        return entry.result

    def cancel(self,job,cancel_raster=True):
        if job.owner is not self:raise ValueError('Graph belongs to a different context.')
        if job.status!='pending':return
        job.status='cancelled';self.counters.cancellations+=1
        if cancel_raster:job.raster_job.cancel()
        entry=self.entries.get(job.node_id)
        if entry and entry.pending is job:entry.pending=None
        if job.submitted:
            if not job.fence:job.fence=self.gl.fence()
            self.retired.append(job)
        else:job._dispose()

    @property
    def busy(self):return bool(self.retired) or any(e.pending for e in self.entries.values())

    def advance(self,target,max_batches=2):
        viewport=self.ctx.viewport;used=0
        try:
            for job in tuple(self.retired):
                if self.gl.ready(job.fence):job._dispose();self.retired.remove(job)
            jobs=[e.pending for e in self.entries.values() if e.pending]
            if jobs:
                first=self.round_robin%len(jobs);jobs=jobs[first:]+jobs[:first]
                self.round_robin+=1
            while jobs and used<max_batches:
                job=jobs.pop(0)
                try:
                    submitted=next(job.iterator);used+=int(submitted)
                    if submitted:jobs.append(job)
                except StopIteration:
                    entry=self.entries[job.node_id];result=GraphResult(self,job)
                    if entry.result:entry.result.release()
                    entry.result,entry.pending,entry.completed=result,None,job
                    job.status,job.result='ready',result;self.counters.builds+=1;job._dispose(published=True)
                except Exception as exc:
                    self.cancel(job);job.status,job.error='failed',str(exc);raise
            return used
        finally:target.use();self.ctx.viewport=viewport

    def release_node(self,node_id):
        entry=self.entries.pop(node_id,None)
        if entry:
            if entry.pending:self.cancel(entry.pending)
            if entry.result:entry.result.release()
        self.raster.release_node('graph:'+node_id)

    def invalidate_source(self):
        for node_id in tuple(self.entries):self.release_node(node_id)

    def release(self):
        if self.closed:return
        self.invalidate_source()
        for job in self.retired:job._dispose()
        self.retired.clear()
        for version in tuple(self.checkpoints):version.release()
        for p in self.programs.values():p.release()
        self.closed=True
