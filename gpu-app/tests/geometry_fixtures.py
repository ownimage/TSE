"""Test-only authored segment records; the production GPU index builds them.

These fixtures bypass detection/fitting to isolate analytic style sampling.
They are never imported by the application.
"""
import math,struct,time
from tse_gpu.pixel_graph import GraphJob,GraphSettings
from tse_gpu.geometry_index import build_geometry_index


def finish(renderer,target,job,seconds=30):
    deadline=time.monotonic()+seconds
    while renderer.neighborhood.busy or renderer.pixel_graphs.busy:
        renderer.neighborhood.advance(target,64);renderer.pixel_graphs.advance(target,64)
        if time.monotonic()>deadline:raise AssertionError(job.stage_name)
        time.sleep(.0001)
    if job.status!='ready':raise AssertionError(job.error)
    return job.result


def authored(renderer,target,node,chains,size=(128,128)):
    """chains: [{'segments': [(P0,P1-or-None,P2),...], 'pixels': 25},...]."""
    g=renderer.pixel_graphs
    base=finish(renderer,target,g.request(node.drawing_id,(),GraphSettings(size,low_threshold=100,high_threshold=100)))
    g.generation+=1
    job=GraphJob(g,node.drawing_id,g.generation,(),base.settings,g.entries[node.drawing_id].completed.raster_job,reuse=base)
    job.planes={k:v.retain() for k,v in base.planes.items()}
    job.buffers={k:v.retain() for k,v in base.buffers.items() if k not in ('chains','fit_segments','fit_chains','geometry_data')}
    records=[];heads=[];paths=[];descriptions=[]
    for chain,spec in enumerate(chains):
        offset=len(records);start=0.;key=(chain+1,100+chain,3)
        descriptions.append(dict(spec,key=key))
        for index,(p0,control,p2) in enumerate(spec['segments']):
            kind=int(control is not None);p1=control if kind else tuple((a+b)/2 for a,b in zip(p0,p2))
            length=math.dist(p0,p1)+math.dist(p1,p2) if kind else math.dist(p0,p2)
            bounds=(*[min(p0[k],p1[k],p2[k]) for k in (0,1)],*[max(p0[k],p1[k],p2[k]) for k in (0,1)])
            records.append(struct.pack('4I16f4I',chain,index,index+1,kind,*p0,*p2,*p1,length,start,*bounds,*[0.]*4,*[0]*4))
            start+=length
        heads.extend([0,0,offset,len(spec['segments'])]);paths.extend([0,spec.get('pixels',25),0,0,*key[:1],0,key[1],key[2]])
    def buffer(name,data):
        job._buffer(name,len(data),True)
        if data:job.buffers[name].buffer.write(data)
    buffer('fit_segments',b''.join(records));buffer('fit_chains',struct.pack(f'{len(heads)}I',*heads))
    buffer('chains',struct.pack(f'{len(paths)}I',*paths))
    job.statistics=dict(base.statistics,chains=len(chains),fit_segments=len(records),fit_lines=0,fit_curves=len(records),ordered_pixels=0)
    for name,bytes in (('scan_values',max(8,8*len(chains))),('scan_prefix',max(8,8*len(chains))),('fit_state',16)):job._buffer(name,bytes)
    job.scratch['fit_state'].buffer.clear()
    job.iterator=build_geometry_index(job);g.entries[node.drawing_id].pending=job
    result=finish(renderer,target,job)
    renderer.commit_canny(node,result)
    return result,descriptions


def closest(point,a,b,c):
    """Independent double oracle: dense bracketing and golden-section minima."""
    def d(t):
        return sum(((1-t)**2*a[k]+2*t*(1-t)*b[k]+t*t*c[k]-point[k])**2 for k in (0,1))
    values=[d(i/96) for i in range(97)];best=min((v,i/96) for i,v in enumerate(values))
    intervals=[(0.,1/96),(95/96,1.)]
    intervals.extend(((i-1)/96,(i+1)/96) for i in range(1,96) if values[i]<=values[i-1] and values[i]<=values[i+1])
    for lo,hi in intervals:
        for _ in range(55):
            u=lo+(hi-lo)*.3819660112501051;v=lo+(hi-lo)*.6180339887498949
            if d(u)<d(v):hi=v
            else:lo=u
        t=(lo+hi)*.5;best=min(best,(d(t),t))
    return best[1],best[0]
