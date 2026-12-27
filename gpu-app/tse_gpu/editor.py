"""GPU pixel/chain authoring and immutable local drawing checkpoints."""
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import math,struct
import moderngl
from .pixel_graph import GraphCounters
from .editor_gpu import EditorJob,StrokeJob,Workspace,apply_delta
from .editor_arena import Arena
from .editor_records import Component,partition_bank
from .editor_versions import Version,EditorAsset,PreviewBinding,build_version
from .raster_canny import _Buffer


def copy_marks(workspace):
    bytes=workspace.pooled['marks'].bytes;workspace.owner.reserve(bytes)
    value=_Buffer(workspace.owner.raster,bytes)
    workspace.owner.ctx.copy_buffer(value.buffer,workspace.buffer('marks'),size=bytes)
    return value


class Editors:
    def __init__(self,renderer):
        self.renderer,self.ctx=renderer,renderer.ctx
        self.graphs=renderer.pixel_graphs;self.raster=renderer.neighborhood;self.gl=self.raster.gl
        self.counters=GraphCounters();self.programs={'scan':self.graphs.programs['scan']}
        self.session=None;self.current=None;self.retired=[];self.revision=0
        self.arena=None
        self.guide_programs=None
        try:
            for name in ('brush','partition','records','maps','inherit','tools'):
                source=(Path(__file__).with_name('shaders')/f'canny_editor_{name}.glsl').read_text()
                source=source.replace('// EDITOR_COMMON',(Path(__file__).with_name('shaders')/'canny_editor_common.glsl').read_text())
                self.programs[name]=self.ctx.compute_shader(source)
            self.arena=Arena(self)
        except Exception:
            for name,p in self.programs.items():
                if name!='scan':p.release()
            if self.arena:self.arena.release()
            raise
    def reserve(self,size):self.graphs.reserve(size)
    @property
    def busy(self):return self.current is not None or bool(self.retired) or bool(self.arena.retired)
    def submit(self,job,callback=None):
        if self.current:raise RuntimeError('Wait for the current drawing command to finish.')
        job.callback=callback;self.current=job;return job
    def advance(self,target,max_batches=2):
        viewport=self.ctx.viewport;used=0
        try:
            self.arena.collect()
            for fence,dispose in tuple(self.retired):
                if self.gl.ready(fence):self.gl.delete_fence(fence);dispose();self.retired.remove((fence,dispose))
            while self.current and used<max_batches:
                job=self.current
                try:
                    submitted=next(job.iterator);used+=int(submitted)
                    if not submitted:break
                except StopIteration:
                    self.current=None;job.status='ready'
                    try:
                        if job.callback:job.callback(job)
                    finally:job._dispose()
                except Exception as exc:
                    self.current=None;job.status,job.error='failed',str(exc)
                    if self.session:self.session.error=str(exc)
                    self.retired.append((self.gl.fence(),job._dispose))
                    raise
            return used
        finally:target.use();self.ctx.viewport=viewport
    def open(self,node,result):
        if self.session:raise RuntimeError('A drawing editor is already open.')
        self.session=Session(self,node,result);return self.session
    def draw(self,session,target,size,region,viewport,options=None):
        options=options or {}
        node=replace(session.preview_node,show_lines=options.get('curves',True),show_pixels=False,
                     show_shadow=session.node.show_shadow and options.get('curves',True))
        self.renderer.draw(target,size,(node,),viewport=viewport,sample_region=region,
            canny_bindings={node.drawing_id:PreviewBinding(session)})
        self.guides(target,size,region,viewport,session.workspace,session.version,options,getattr(session,'selected',None))
    def guides(self,target,size,region,viewport,workspace,version,options,selection=None):
        if self.guide_programs is None:
            folder=Path(__file__).with_name('shaders')
            fragment=(folder/'canny_editor_guides.frag').read_text().replace('// EDITOR_COMMON',(folder/'canny_editor_common.glsl').read_text())
            p=self.ctx.program(vertex_shader=(folder/'fullscreen.vert').read_text(),fragment_shader=fragment)
            q=self.ctx.program(vertex_shader=(folder/'canny_editor_guides.vert').read_text(),fragment_shader=(folder/'canny_fit_review.frag').read_text())
            self.guide_programs=(p,self.ctx.vertex_array(p,[]),q,self.ctx.vertex_array(q,[]))
        p,v,q,w=self.guide_programs
        target.use();self.ctx.viewport=viewport;self.ctx.enable(moderngl.BLEND)
        self.ctx.blend_func=moderngl.SRC_ALPHA,moderngl.ONE_MINUS_SRC_ALPHA
        self.arena.buffer.bind_to_storage_buffer(0)
        for unit,(name,uniform) in enumerate((('map','pixel_map'),('flags','flags_map'),('constraints','constraints_map'),('labels','labels_map'))):
            workspace.texture(name).use(unit);p[uniform].value=unit
        p['output_size'].value=size;p['viewport_origin'].value=viewport[:2];p['region'].value=region
        p['root'].value=version.root;p['color_mode'].value=options.get('color_mode',0)
        for name,key in (('show_edges','edges'),('show_nodes','nodes'),('show_grid','grid'),('show_constraints','vertices')):p[name].value=options.get(key,True)
        v.render(mode=moderngl.TRIANGLES,vertices=3)
        self.arena.buffer.bind_to_storage_buffer(0)
        q['output_size'].value=size;q['region'].value=(region[0],1-region[3],region[2],1-region[1]);q['aspect'].value=workspace.size[0]/workspace.size[1]
        q['selected_component'].value=selection.component if selection else 0xffffffff;q['selected_chain'].value=selection.chain if selection else 0xffffffff
        q['straight'].value=options.get('straight',False)
        for comp in version.components.values():
            instances=comp.bank.statistics['fit_lines'] if options.get('straight',False) else comp.segments
            if not instances:continue
            q['bank'].value=comp.bank.header;q['descriptor'].value=comp.descriptor
            for key,mode,vertices in (('segments',0,288),('controls',1,12),('vertices',2,18)):
                if options.get(key,key=='vertices'):
                    q['mode'].value=mode;w.render(mode=moderngl.TRIANGLES,vertices=vertices,instances=instances)
        self.ctx.disable(moderngl.BLEND)
    def review_asset(self,target,size,result,stage,region,viewport):
        if stage not in ('cleaned','graph','nodes','components','chains','fit_lines','fit_curves','fit_controls','fit_compare'):
            return self.renderer.draw_canny_stage(target,size,result.base,stage,region,viewport)
        target.use();self.ctx.viewport=viewport;self.ctx.clear(.035,.045,.055,1.,viewport=viewport)
        workspace=SimpleNamespace(size=result.settings.size,texture=lambda name:result.texture(
            {'map':'cleaned','flags':'graph','labels':'editor_labels','constraints':'editor_constraints'}[name]))
        options=dict(edges=stage in ('cleaned','graph','chains','components','nodes','fit_compare'),nodes=stage in ('graph','nodes'),
            grid=False,vertices=stage.startswith('fit_'),segments=stage.startswith('fit_'),controls=stage=='fit_controls',straight=stage=='fit_lines',
            color_mode=1 if stage=='components' else 2 if stage in ('chains','fit_compare') else 0)
        self.guides(target,size,region,viewport,workspace,result.editor_version,options)
    def close(self):
        session=self.session;self.session=None
        if self.current:
            job=self.current;self.current=None;job.status='cancelled'
            self.retired.append((self.gl.fence(),job._dispose))
        if session:self.retired.append((self.gl.fence(),session.dispose))
    def release(self,release_arena=True):
        self.close()
        for fence,dispose in self.retired:self.gl.delete_fence(fence);dispose()
        self.retired.clear()
        if release_arena:self.arena.release()
        if self.guide_programs:
            p,v,q,w=self.guide_programs;v.release();p.release();w.release();q.release()
        for name,p in self.programs.items():
            if name!='scan':p.release()


class Session:
    def __init__(self,owner,node,result):
        self.owner,self.node=owner,node;self.base=result.clone();self.workspace=None
        self.version=None;self.error='';self.epoch=1;self.history=[];self.position=0
        self.dirty=False;self.auto_update=True;self.closed=False;self.stroke=None
        self.ready=False;self.selected=None
        self.history_budget=32*1024*1024;self.history_trimmed=0
        self.preview_node=replace(node,drawing_id='editor-view:'+node.drawing_id,chain_styles=(),use_authored_styles=True,background=(1.,1.,1.,1.))
        try:
            self.workspace=Workspace(owner,result)
            job=EditorJob(owner,self.workspace);job.iterator=self.initialise(job)
            owner.submit(job)
        except Exception:
            if self.workspace:self.workspace.release()
            self.base.release();raise
    @property
    def busy(self):return self.owner.current is not None
    def initialise(self,job):
        w=self.workspace;w.bind(job);components={};bank=None;style=None
        try:
            if isinstance(self.base,EditorAsset):
                self.version=self.base.editor_version.retain()
                if self.node.chain_styles or not self.node.use_authored_styles:
                    style=self.owner.renderer.canny_styles.get(self.node).retain()
                    p=self.owner.programs['records'];job.bindings.update({0:self.owner.arena.buffer,2:style.buffer})
                    for key,comp in self.version.components.items():
                        yield from self.owner.arena.ensure(job,(comp.styles.bytes,))
                        payload=self.owner.arena.copy(comp.styles)
                        replacement=Component(comp.bank,key,comp.index,comp.chains,comp.segments,payload);components[key]=replacement
                        yield from job._linear(p,comp.chains,mode=11,styles=payload.start,override_count=len(style.key),use_authored=self.node.use_authored_styles)
                    version=yield from build_version(job,components,previous=self.version)
                    self.version.release();self.version=version
            else:
                bank,allocation=yield from partition_bank(job,self.base)
                p=self.owner.programs['records'];style=self.owner.renderer.canny_styles.get(self.node).retain()
                job.bindings.update({0:self.owner.arena.buffer,2:style.buffer})
                job._set(p,bank=bank.header,descriptor=bank.chunks['descriptors'].start,override_count=len(style.key))
                yield from job._linear(p,len(allocation),mode=6)
                for key,chains,segments,index in allocation:
                    yield from self.owner.arena.ensure(job,(max(16,32*chains),))
                    payload=self.owner.arena.allocate(max(16,32*chains))
                    comp=Component(bank,key,index,chains,segments,payload);components[key]=comp
                    yield from job._linear(p,chains,mode=0,descriptor=comp.descriptor,styles=payload.start)
                self.version=yield from build_version(job,components)
            p=self.owner.programs['maps'];w.bind(job)
            job._image(2,w.texture('flags'));job._image(3,w.texture('labels'))
            job._sample(0,self.base.texture('cleaned'));job._sample(1,self.base.texture('graph'))
            edited=isinstance(self.base,EditorAsset)
            job._sample(2,self.base.texture('editor_labels' if edited else 'components'))
            job._sample(3,self.base.texture('editor_constraints') if edited else w.texture('constraints'))
            yield from job._linear(p,w.n,mode=0,size=w.size,source_map=0,source_flags=1,source_labels=2,source_constraints=3,
                source_edited=edited)
            yield from job._wait(w.buffer('state'),1)
            self.ready=True
        finally:
            for value in components.values():value.release()
            if bank:bank.release()
            if style:style.release()
    def begin_stroke(self,operation,radius,point):
        if self.busy or not self.version:raise RuntimeError('Drawing is still updating.')
        self.error=''
        self.epoch+=1;job=StrokeJob(self.owner,self.workspace,operation,radius)
        job.before_marks=copy_marks(self.workspace) if self.dirty else None
        job.append(point,point);self.stroke=job;self.owner.submit(job,self.stroke_ready)
        return job
    def pick(self,point,callback):
        if self.busy or self.dirty or not self.version:return False
        from .editor_tools import pick
        job=EditorJob(self.owner,self.workspace);request_epoch=self.epoch
        def run():job.result=yield from pick(job,self,point)
        job.iterator=run()
        self.owner.submit(job,lambda j:callback(j.result) if j.result.epoch==self.epoch==request_epoch else None)
        return True
    def vertex(self,selection,point,remove=False):
        if self.busy or self.dirty:return
        from .editor_tools import resolve_vertex
        job=EditorJob(self.owner,self.workspace)
        def run():job.result=yield from resolve_vertex(job,self,selection,point)
        job.iterator=run()
        def done(j):
            data=j.result;index=data[20] if remove else data[17]
            if index in (0,data[22]-1,0xffffffff):self.error='Chain endpoints are fixed.';return
            if remove and data[19]>__import__('struct').unpack('I',__import__('struct').pack('f',36.))[0]:self.error='Click a fitting vertex to remove it.';return
            native=data[26] if remove else selection.native
            p=(native%self.workspace.size[0]+.5,native//self.workspace.size[0]+.5)
            self.begin_stroke(4 if remove else 3,.5,p);self.end_stroke()
        self.owner.submit(job,done)
    def chain_command(self,commands,radius,tool,**options):
        if self.busy or self.dirty:raise RuntimeError('Update curves before editing chains.')
        from .editor_tools import style,delete_chains
        self.epoch+=1;job=EditorJob(self.owner,self.workspace)
        if tool in ('delete','keep'):
            before=copy_marks(self.workspace) if self.dirty else None
            def run():job.result=yield from delete_chains(job,self,commands,radius,keep=tool=='keep',chosen=options.get('chosen'))
            job.iterator=run();job.cancelled=False;job.before_marks=before
            def done(j):self.stroke_ready(j)
        else:
            def run():job.result=yield from style(job,self,commands,radius,**options)
            job.iterator=run()
            def done(j):
                if j.result:
                    for old in self.history[self.position:]:old.release()
                    self.history=self.history[:self.position];entry=History(None,self.version,False,None,None)
                    entry.after.release();entry.after=j.result.retain();entry.after_dirty=False
                    entry.before_node=entry.after_node=self.node
                    self.version.release();self.version=j.result;self.history.append(entry);self.position+=1;self.trim_history()
        self.owner.submit(job,done)
    def move_stroke(self,point):
        if self.stroke and self.stroke.status=='pending':
            last=self.stroke.commands[-1][1];self.stroke.append(last,point)
    def end_stroke(self,cancel=False):
        if self.stroke:self.stroke.finished=True;self.stroke.cancelled=cancel
    def stroke_ready(self,job):
        self.stroke=None
        if job.error:self.error=job.error
        if job.cancelled:
            if job.before_marks:self.owner.ctx.copy_buffer(self.workspace.buffer('marks'),job.before_marks.buffer,size=job.before_marks.bytes)
            else:self.workspace.buffer('marks').clear()
            return
        if job.result and job.result.count:
            for old in self.history[self.position:]:old.release()
            self.history=self.history[:self.position]
            entry=History(job.result,self.version,self.dirty,job.before_marks,None if self.auto_update else copy_marks(self.workspace));job.before_marks=None
            entry.before_node=entry.after_node=self.node
            self.history.append(entry);self.position+=1;self.dirty=True
            self.trim_history()
            if self.auto_update:self.refit(entry)
        elif job.result:job.result.buffer.release()
    def refit(self,entry=None):
        if self.busy or not self.dirty:return
        from .editor_rebuild import rebuild
        job=EditorJob(self.owner,self.workspace)
        before=copy_marks(self.workspace) if entry is None else None
        if before:job.buffers['manual_before_marks']=before
        def run():
            version,cache=yield from rebuild(job,self)
            if entry is None:
                job.buffers.pop('manual_before_marks',None)
                change=History(None,self.version,self.dirty,before,None)
                change.before_node=change.after_node=self.node
                for old in self.history[self.position:]:old.release()
                self.history=self.history[:self.position];self.history.append(change);self.position+=1
            else:change=entry
            change.after.release();change.after=version.retain();change.cache=cache;change.after_dirty=False
            if change.after_marks:change.after_marks.release()
            change.after_marks=None
            self.version.release();self.version=version;self.dirty=False
            self.trim_history()
        job.iterator=run();self.owner.submit(job)
    def restore(self,redo):
        if self.busy:return
        index=self.position if redo else self.position-1
        if not 0<=index<len(self.history):return
        self.epoch+=1;job=EditorJob(self.owner,self.workspace);entry=self.history[index]
        def run():
            from .editor_rebuild import restore_cache
            if entry.cache:yield from restore_cache(job,entry.cache,redo)
            if entry.delta:yield from apply_delta(job,entry.delta,redo)
            marks=entry.after_marks if redo else entry.before_marks
            if marks:self.owner.ctx.copy_buffer(self.workspace.buffer('marks'),marks.buffer,size=marks.bytes)
            else:self.workspace.buffer('marks').clear()
        job.iterator=run()
        def done(_):
            self.position+=1 if redo else -1;self.dirty=entry.after_dirty if redo else entry.before_dirty
            self.version.release();self.version=(entry.after if redo else entry.before).retain()
            self.node=entry.after_node if redo else entry.before_node
        self.owner.submit(job,done)
    def fit_settings(self,**changes):
        if self.busy or self.dirty:return
        new=replace(self.node,generation=replace(self.node.generation,**changes))
        if new.generation==self.node.generation:return
        for old in self.history[self.position:]:old.release()
        self.history=self.history[:self.position]
        entry=History(None,self.version,False,None,None);entry.before_node=self.node;entry.after_node=new
        self.history.append(entry);self.position+=1;self.node=new
        self.workspace.buffer('marks').clear(chunk=b'\xff\xff\xff\xff');self.dirty=True
        self.refit(entry)
    @property
    def history_bytes(self):return sum(e.bytes for e in self.history)
    def trim_history(self):
        while len(self.history)>1 and (len(self.history)>64 or self.history_bytes>self.history_budget):
            self.drop_oldest_history()
    def drop_oldest_history(self):
        self.history.pop(0).release();self.position=max(0,self.position-1);self.history_trimmed+=1
    def dispose(self):
        if self.closed:return
        self.closed=True
        for item in self.history:item.release()
        self.history.clear();self.stroke=None
        if self.version:self.version.release()
        self.base.release();self.workspace.release()
        if self.owner.renderer._canny_styles:self.owner.renderer.canny_styles.release_node(self.preview_node.drawing_id)
    def make_asset(self,callback):
        if self.busy or self.dirty:raise RuntimeError('Update curves before applying the drawing.')
        if sum(c.conflicts for c in self.version.components.values()):raise ValueError('Resolve conflicting chain styles before applying.')
        from .neighborhood import _Plane
        job=EditorJob(self.owner,self.workspace)
        def run():
            planes={};fbos=[]
            try:
                for dest,source in (('cleaned','map'),('graph','flags'),('editor_labels','labels'),('editor_constraints','constraints')):
                    components=2 if source=='labels' else 1;self.owner.reserve(components*4*self.workspace.n)
                    plane=_Plane(self.owner.raster,self.workspace.size,components,'u4');planes[dest]=plane
                    a=self.owner.ctx.framebuffer([self.workspace.texture(source)]);b=self.owner.ctx.framebuffer([plane.texture]);fbos.extend((a,b))
                    self.owner.ctx.copy_framebuffer(b,a);job.submitted=True
                yield from job._wait(self.workspace.buffer('state'),1)
                asset=EditorAsset(self.owner.graphs,self.base,self.version,planes)
                asset.settings=replace(self.workspace.settings,line_tolerance=self.node.generation.line_tolerance,curve_preference=self.node.generation.curve_preference)
                job.result=asset
            finally:
                for f in fbos:f.release()
                for p in planes.values():p.release()
        job.iterator=run();self.owner.submit(job,lambda j:callback(j.result))


class History:
    def __init__(self,delta,version,dirty,before_marks,after_marks):
        self.delta,self.cache=delta,None;self.before=version.retain();self.after=version.retain()
        self.before_dirty,self.after_dirty=dirty,True
        self.before_marks,self.after_marks=before_marks,after_marks
    @property
    def bytes(self):
        return sum(value.bytes for value in (self.delta.buffer if self.delta else None,self.cache.buffer if self.cache else None,
                   self.before_marks,self.after_marks) if value is not None)
    def release(self):
        if self.delta:self.delta.buffer.release()
        if self.cache:self.cache.buffer.release()
        self.before.release();self.after.release()
        if self.before_marks:self.before_marks.release()
        if self.after_marks:self.after_marks.release()
