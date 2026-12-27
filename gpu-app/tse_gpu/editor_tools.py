"""GPU picking and chain/style commands. Only compact picks return to Qt."""
from types import SimpleNamespace
import math
from .editor_gpu import EditorJob
from .editor_records import Component
from .editor_versions import build_version


def bind(job,session):
    w=session.workspace;w.bind(job)
    job.borrow('tool_selection',w.pool('tool_selection',session.owner.arena.payload.bytes//256))
    job.borrow('pick_state',w.pool('pick_state',128))
    job.bindings.update({0:session.owner.arena.buffer,1:w.buffer('tool_selection'),2:w.buffer('pick_state'),
        3:job.scratch['scan_values'].buffer,4:job.scratch['scan_prefix'].buffer,5:w.buffer('work')})
    job._sample(0,w.texture('flags'));job._sample(1,w.texture('labels'))
    p=job.owner.programs['tools'];job._set(p,size=w.size,root=session.version.root,epoch=session.epoch,cache_flags=0,cache_labels=1)
    return p


def pick(job,session,point,radius=2):
    p=bind(job,session)
    yield from job._linear(p,1,mode=6,point_native=point,radius=min(6.,radius))
    data=yield from job._wait(session.workspace.buffer('pick_state'),32)
    return SimpleNamespace(epoch=data[0],native=data[1],component=data[2],chains=tuple(data[4:4+data[3]]))


def resolve_vertex(job,session,selection,point):
    p=bind(job,session)
    yield from job._linear(p,1,mode=7,component=selection.component,chain=selection.chain,native=selection.native,point_native=point)
    while True:
        yield from job._linear(p,1,mode=8)
        data=yield from job._wait(session.workspace.buffer('pick_state'),32)
        if data[21]:return data


def select_stroke(job,session,commands,radius,chosen=None):
    w=session.workspace;p=bind(job,session)
    yield from job._linear(p,w.pooled['tool_selection'].bytes//4,mode=0)
    if chosen:
        yield from job._linear(p,1,mode=9,component=chosen.component,chain=chosen.chain)
    else:
        for a,b in commands:
            left=max(0,math.floor(min(a[0],b[0])-radius));bottom=max(0,math.floor(min(a[1],b[1])-radius))
            right=min(w.size[0],math.ceil(max(a[0],b[0])+radius));top=min(w.size[1],math.ceil(max(a[1],b[1])+radius))
            extent=(right-left,top-bottom)
            if min(extent)>0:yield from job._linear(p,math.prod(extent),mode=1,origin=(left,bottom),extent=extent,line=a+b,radius=radius)


def style(job,session,commands,radius,operation,color=(0.,0.,0.,1.),assignment=0,remap=(1,2,3,4),whole=False,chosen=None):
    yield from select_stroke(job,session,commands,radius,chosen)
    p=bind(job,session);w=session.workspace;updates={};created=[];directory=None
    try:
        job._set(p,whole=whole,operation=operation,color=color,assignment=assignment,remap=remap,
            equalize=session.node.equalize,thresholds=(session.node.short_length,session.node.medium_length,session.node.long_length))
        for key,comp in session.version.components.items():
            w.buffer('pick_state').clear()
            yield from job._linear(p,comp.chains,mode=5,styles=comp.styles.start)
            touched,=yield from job._wait(w.buffer('pick_state'),1)
            if not touched:continue
            yield from job.owner.arena.ensure(job,(comp.styles.bytes,))
            payload=job.owner.arena.copy(comp.styles)
            w.buffer('pick_state').clear()
            yield from job._linear(p,comp.chains,mode=4,styles=comp.styles.start,output_styles=payload.start,descriptor=comp.descriptor)
            changed,conflicts=yield from job._wait(w.buffer('pick_state'),2)
            if not changed:payload.release();continue
            replacement=Component(comp.bank,key,comp.index,comp.chains,comp.segments,payload);replacement.conflicts=conflicts
            updates[key]=replacement;created.append(replacement)
        if not created:return None
        directory=session.version.components.evolve(updates=updates)
        return (yield from build_version(job,directory,previous=session.version))
    finally:
        if directory is not None:directory.release()
        for c in created:c.release()


def delete_chains(job,session,commands,radius,keep=False,chosen=None):
    yield from select_stroke(job,session,commands,radius,chosen)
    w=session.workspace;p=bind(job,session)
    yield from job._linear(p,w.n,mode=2,keep=keep)
    count,_=yield from job._scan(w.n)
    p=bind(job,session);yield from job._linear(p,w.n,mode=3)
    brush=job.owner.programs['brush'];w.bind(job)
    job._set(brush,size=w.size,cache_flags=0,cache_labels=1,mark_words=w.words,operation=1,redo=False)
    yield from job._linear(brush,w.n,mode=0)
    yield from job._linear(brush,1,mode=3,work_count=count)
    while count:
        yield from job._linear(brush,1,mode=4)
        _,_,done,_,error=yield from job._wait(w.buffer('state'),5)
        if error:raise RuntimeError('Chain removal continuation capacity exceeded.')
        if done:break
    yield from job._linear(brush,w.n,mode=5)
    changed,_=yield from job._scan(w.n)
    job._buffer('delta',32*changed,True)
    w.bind(job);job._bind(b0='delta')
    yield from job._linear(brush,w.n,mode=6)
    yield from job._wait(w.buffer('state'),1)
    return SimpleNamespace(buffer=job.buffers.pop('delta'),count=changed)
