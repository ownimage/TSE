"""Affected-component graph updates from GPU-authored pixels, never redetection."""
from dataclasses import replace
from types import SimpleNamespace
from .pixel_graph import GraphJob
from .neighborhood import _Plane
from .editor_records import partition_bank,Component
from .editor_versions import build_version


def bind_maps(job):
    w=job.workspace;w.bind(job)
    job._bind(b0='scan_values',b1='scan_prefix',b2='work',b3='marks')
    job.bindings[4]=job.owner.arena.buffer
    job._image(2,w.texture('flags'));job._image(3,w.texture('labels'))


def rebuild(job,session):
    w=session.workspace;owner=job.owner;g=owner.graphs;p=owner.programs['maps']
    mask=None;bank=None;new_components={};graph_job=None;version=None;directory=None
    try:
        bind_maps(job)
        yield from job._linear(p,w.n,mode=5,size=w.size,mark_words=w.words)
        count,_=yield from job._scan(w.n)
        job._buffer('affected_ids',4*count)
        bind_maps(job);job._bind(b2='affected_ids')
        yield from job._linear(p,w.n,mode=6)
        affected=yield from job._wait(job.scratch['affected_ids'].buffer,count)
        owner.reserve(4*w.n);mask=_Plane(owner.raster,w.size,1,'u4')
        bind_maps(job);job._image(4,mask.texture,False)
        yield from job._linear(p,w.n,mode=1)
        yield from job._wait(w.buffer('state'),1)
        base=session.base.base if hasattr(session.base,'base') else session.base
        planes={name:value for name,value in base.planes.items() if name in (
            'input','luminance','normalized_luminance','convolution_x','convolution_y','gradient','magnitude','classification')}
        planes['edges']=mask
        materialized=SimpleNamespace(status='ready',error='',key=('authored-pixels',session.node.drawing_id,session.epoch),
            generation=base.revisions['raster'],cancel=lambda:None,
            result=SimpleNamespace(planes=planes,buffers={k:v for k,v in base.buffers.items() if k=='histogram'},input_key=session.base.input_key))
        g.generation+=1;uid='editor-work:'+session.node.drawing_id
        settings=replace(w.settings,legacy_build=False,line_tolerance=session.node.generation.line_tolerance,curve_preference=session.node.generation.curve_preference)
        graph_job=GraphJob(g,uid,g.generation,(),settings,materialized,authored=True)
        # The constraint texture is frozen while this component job is active.
        graph_job.authored_constraints=w.planes['constraints'].retain()
        graph_job.iterator=graph_job._run()
        g.entries[uid]=SimpleNamespace(pending=graph_job,result=None,completed=None)
        while graph_job.status=='pending':yield False
        if graph_job.status!='ready':raise RuntimeError(graph_job.error or 'Component update was cancelled.')
        result=graph_job.result;bank,allocation=yield from partition_bank(job,result)
        records=owner.programs['records'];job.bindings[0]=owner.arena.buffer
        # No CPU override is read here: inheritance uses the exact visible
        # component styles of the opening version on GPU.
        job._set(records,bank=bank.header,descriptor=bank.chunks['descriptors'].start,override_count=0)
        yield from job._linear(records,len(allocation),mode=6)
        for key,chains,segments,index in allocation:
            yield from owner.arena.ensure(job,(max(16,32*chains),))
            payload=owner.arena.allocate(max(16,32*chains));comp=Component(bank,key,index,chains,segments,payload)
            new_components[key]=comp
            yield from job._linear(records,chains,mode=0,descriptor=comp.descriptor,styles=payload.start)
            q=owner.programs['inherit'];job._buffer('inherit_tasks_'+str(index),48*chains)
            job.bindings.update({0:owner.arena.buffer,1:job.scratch['inherit_tasks_'+str(index)].buffer,2:w.buffer('state')})
            job._sample(0,w.texture('labels'));job._set(q,cache_labels=0,size=w.size,bank=bank.header,
                descriptor=comp.descriptor,styles=payload.start,old_root=session.version.root)
            yield from job._linear(q,chains,mode=0)
            w.buffer('state').clear()
            while chains:
                # Preserve accumulated conflict count in word one.
                w.buffer('state').write(b'\0\0\0\0',offset=0)
                yield from job._linear(q,chains,mode=1)
                remaining,conflicts=yield from job._wait(w.buffer('state'),2)
                if not remaining:break
            comp.conflicts=conflicts if chains else 0
        directory=session.version.components.evolve(removed=affected,updates=new_components)
        version=yield from build_version(job,directory)
        # Exact cache deltas cover the old/new affected components. Undo never
        # reruns tracing, fitting, classification, or detector stages.
        bind_maps(job);job._sample(1,result.texture('graph'));job._sample(2,result.texture('components'))
        job._set(p,source_flags=1,source_labels=2,size=w.size,mark_words=w.words)
        yield from job._linear(p,w.n,mode=2)
        changed,_=yield from job._scan(w.n)
        latest=session.history[session.position-1].bytes if session.position else 0
        if 16*changed+latest>session.history_budget:
            raise ValueError('This change exceeds the editor history budget. Undo the pixel change or cancel this draft.')
        job._buffer('cache_delta',16*changed,True)
        bind_maps(job);job._bind(b2='cache_delta')
        job._sample(1,result.texture('graph'));job._sample(2,result.texture('components'))
        yield from job._linear(p,w.n,mode=3)
        yield from job._wait(w.buffer('state'),1)
        delta=SimpleNamespace(buffer=job.buffers.pop('cache_delta'),count=changed)
        w.buffer('marks').clear()
        ready=version;version=None
        return ready,delta
    finally:
        if version:version.release()
        if directory is not None:directory.release()
        for c in new_components.values():c.release()
        if bank:bank.release()
        if graph_job:
            if graph_job.status=='pending':g.cancel(graph_job)
            g.release_node(graph_job.node_id)
        if mask:mask.release()


def restore_cache(job,delta,redo):
    bind_maps(job);job.borrow('cache_history',delta.buffer);job._bind(b2='cache_history')
    p=job.owner.programs['maps']
    yield from job._linear(p,delta.count,mode=4,size=job.workspace.size,redo=redo)
    yield from job._wait(job.workspace.buffer('state'),1)
