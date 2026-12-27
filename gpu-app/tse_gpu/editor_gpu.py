"""Context-owned editor commands, exact GPU deltas and reusable scan scratch."""
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
import math,struct
import moderngl
from .pixel_graph import GraphJob,GraphCounters
from .raster_canny import _Buffer
from .neighborhood import _Plane


class EditorJob(GraphJob):
    def __init__(self,owner,workspace,iterator=None):
        self.owner,self.workspace=owner,workspace
        self.settings=workspace.settings;self.stage_name='Editing drawing';self.stage_fraction=0.
        self.planes,self.buffers,self.scratch={},{},{}
        self.bindings,self.samplers,self.images,self.uniform_values={},{},{},{}
        self.fence,self.submitted,self.reuse=None,False,None
        self.batches,self.fit_batches=0,0
        self.status,self.error,self.result='pending','',None
        self.iterator=iterator
    def _dispose(self,published=False):
        if self.iterator:self.iterator.close()
        super()._dispose(published)
    def borrow(self,name,value):
        target=self.scratch if name in ('scan_values','scan_prefix') else self.buffers
        if name not in target:target[name]=value.retain()
    def _buffer(self,name,size,persistent=False):
        if name.startswith(('scan_out_','scan_total_')):
            # The base scan names include a dispatch number. Reuse by level.
            name='scan_'+name.split('_')[1]+'_'+name.rsplit('_',1)[1]
            value=self.workspace.pool(name,size);self.borrow(name,value);return value.buffer
        return super()._buffer(name,size,persistent)


class Workspace:
    def __init__(self,owner,result):
        self.owner,self.settings=owner,result.settings
        self.size=result.settings.size;self.n=math.prod(self.size);self.words=(self.n+31)//32
        self.planes={};self.pooled={};self.closed=False
        try:
            for name,components in (('map',1),('constraints',1),('flags',1),('labels',2)):
                owner.reserve(components*4*self.n);self.planes[name]=_Plane(owner.raster,self.size,components,'u4')
            for name,size in (('scan_values',8*self.n),('scan_prefix',8*self.n),('work',4*self.n),('stack',8*self.n),
                              ('old',8*self.n),('visits',8*self.n),('state',64),('marks',8*self.words)):
                self.pool(name,size)
            self.pooled['marks'].buffer.clear()
        except Exception:self.release();raise
    def pool(self,name,size):
        size=max(16,size);value=self.pooled.get(name)
        if value and value.bytes>=size:return value
        self.owner.reserve(size);new=_Buffer(self.owner.raster,size)
        if value:value.release()
        self.pooled[name]=new;return new
    def texture(self,name):return self.planes[name].texture
    def buffer(self,name):return self.pooled[name].buffer
    def bind(self,job):
        for name,value in self.pooled.items():job.borrow(name,value)
        job._bind(b0='work',b1='scan_values',b2='scan_prefix',b3='state',b4='stack',b5='old',b6='visits',b7='marks')
        job._image(0,self.texture('map'));job._image(1,self.texture('constraints'))
        job._sample(0,self.texture('flags'));job._sample(1,self.texture('labels'))
    def release(self):
        if self.closed:return
        self.closed=True
        for p in self.planes.values():p.release()
        for b in self.pooled.values():b.release()
        self.planes.clear();self.pooled.clear()


class StrokeJob(EditorJob):
    def __init__(self,owner,workspace,operation,radius):
        super().__init__(owner,workspace)
        self.operation,self.radius=operation,radius
        self.commands=[];self.finished=False;self.cancelled=False
        self.before_marks=None
        self.iterator=self.run()
    def _dispose(self,published=False):
        if self.before_marks:self.before_marks.release();self.before_marks=None
        super()._dispose(published)
    def append(self,a,b):self.commands.append((a,b))
    def run(self):
        try:
            yield from self.run_stroke()
        except Exception as exc:
            # Scratch old/visits are the sparse gesture journal, independent
            # of whether allocating the final compact delta succeeded.
            self.error=str(exc);self.cancelled=True
            w=self.workspace;p=self.owner.programs['brush'];w.bind(self)
            self._set(p,size=w.size)
            yield from self._linear(p,w.n,mode=8)
            yield from self._wait(w.buffer('state'),1)
    def run_stroke(self):
        w=self.workspace;p=self.owner.programs['brush'];w.bind(self)
        self._set(p,size=w.size,cache_flags=0,cache_labels=1,mark_words=w.words,operation=self.operation,redo=False)
        yield from self._linear(p,w.n,mode=0)
        cursor=0
        while not self.finished or cursor<len(self.commands):
            if self.cancelled:break
            if cursor==len(self.commands):yield False;continue
            a,b=self.commands[cursor];cursor+=1
            left=max(0,math.floor(min(a[0],b[0])-self.radius));bottom=max(0,math.floor(min(a[1],b[1])-self.radius))
            right=min(w.size[0],math.ceil(max(a[0],b[0])+self.radius));top=min(w.size[1],math.ceil(max(a[1],b[1])+self.radius))
            extent=(right-left,top-bottom);count=math.prod(extent)
            if min(extent)<=0:continue
            w.bind(self)
            yield from self._linear(p,count,mode=1,origin=(left,bottom),extent=extent,line=a+b,radius=self.radius)
            active,_=yield from self._scan(count)
            w.bind(self);yield from self._linear(p,count,mode=2)
            yield from self._linear(p,1,mode=3,work_count=active)
            while active:
                yield from self._linear(p,1,mode=4)
                _,_,done,_,error=yield from self._wait(w.buffer('state'),5)
                if error:raise RuntimeError('Ordered brush continuation capacity exceeded.')
                if done:break
        w.bind(self)
        if self.cancelled:
            yield from self._linear(p,w.n,mode=8);yield from self._wait(w.buffer('state'),1)
            return
        yield from self._linear(p,w.n,mode=5)
        changed,_=yield from self._scan(w.n)
        session=self.owner.session
        metadata=(self.before_marks.bytes if self.before_marks else 0)+(w.pooled['marks'].bytes if session and not session.auto_update else 0)
        if session and 32*changed+metadata>session.history_budget:
            raise ValueError('This gesture exceeds the undo budget. The gesture was cancelled.')
        self._buffer('delta',32*changed,True)
        w.bind(self);self._bind(b0='delta')
        yield from self._linear(p,w.n,mode=6)
        yield from self._wait(w.buffer('state'),1)
        self.result=SimpleNamespace(buffer=self.buffers.pop('delta'),count=changed)


def apply_delta(job,delta,redo):
    w=job.workspace;p=job.owner.programs['brush'];w.bind(job)
    job.borrow('history_delta',delta.buffer);job._bind(b0='history_delta')
    yield from job._linear(p,delta.count,mode=7,size=w.size,redo=redo)
    yield from job._wait(w.buffer('state'),1)
