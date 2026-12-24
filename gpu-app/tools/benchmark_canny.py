"""Measure complete raster Canny on hardware GL 4.3; read no image data."""
from dataclasses import asdict,replace
from pathlib import Path
import argparse
import importlib.metadata
import json
import random
import sys
import time

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import moderngl
from PIL import Image,ImageDraw
from tse_gpu.renderer import Renderer
from tse_gpu.raster_canny import CannySettings


def run(owner,target,job):
    started=time.perf_counter()
    query=owner.ctx.query(time=True)
    with query:
        deadline=time.monotonic()+90
        while owner.busy:
            submitted=owner.advance(target,max_batches=64)
            if time.monotonic()>deadline:raise RuntimeError('Canny benchmark timed out.')
            if not submitted:time.sleep(.0001)
    fence=owner.gl.fence()
    try:
        while not owner.gl.ready(fence):
            if time.monotonic()>deadline:raise RuntimeError('Timer completion timed out.')
            time.sleep(.0001)
        if job.status!='ready':raise RuntimeError(job.error)
        return dict(wall_ms=(time.perf_counter()-started)*1000,gpu_elapsed_ms=query.elapsed/1e6,
                    connectivity_rounds=job.rounds,resident_bytes=owner.counters.allocated_bytes,
                    peak_bytes=owner.counters.peak_bytes)
    finally:owner.gl.delete_fence(fence)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sides',type=int,nargs='+',default=[1024,2048,4096])
    parser.add_argument('--memory-budget-mib',type=int,default=1536,
                        help='Explicit measurement budget; normal owner uses 256 MiB.')
    parser.add_argument('--output',type=Path,default=Path('.test-output/canny-benchmark.json'))
    args=parser.parse_args()
    ctx=moderngl.create_standalone_context(require=430);renderer=Renderer(ctx)
    target=ctx.simple_framebuffer((32,32));target.use()
    try:
        if any(x in renderer.device.lower() for x in ('llvmpipe','softpipe','software','gdi generic','swiftshader')):
            raise RuntimeError('Hardware GPU required.')
        owner=renderer.neighborhood;owner.memory_budget=args.memory_budget_mib*1024*1024
        rows=[]
        for pattern in ('clean','noise'):
            # Test input creation only, never a production image processing path.
            if pattern=='clean':
                image=Image.new('RGBA',(1024,1024),'black');draw=ImageDraw.Draw(image)
                draw.ellipse((91,87,891,923),fill='white')
                draw.polygon(((43,901),(503,141),(987,837)),fill=(90,160,210,255))
                data=image.tobytes()
            else:
                data=bytearray(random.Random(917).randbytes(1024*1024*4))
                data[3::4]=bytes([255])*(1024*1024)
            renderer.upload((1024,1024),data)
            run(owner,target,owner.request('warmup',(),CannySettings((256,256))))
            owner.release_node('warmup')
            for side in args.sides:
                settings=CannySettings((side,side),contrast_normalized=True,radius=5.61 if pattern=='clean' else 1.8)
                cases={}
                for name,value in (('initial',settings),('threshold_edit',replace(settings,low_threshold=15,high_threshold=30)),
                                   ('gaussian_edit',replace(settings,low_threshold=15,high_threshold=30,radius=2.,kernel_width=9))):
                    before=asdict(owner.counters);owner.counters.peak_bytes=owner.counters.allocated_bytes
                    started=time.perf_counter();job=owner.request('measurement',(),value)
                    request_ms=(time.perf_counter()-started)*1000
                    measurement=run(owner,target,job)
                    measurement.update(request_ms=request_ms,total_ms=request_ms+measurement['wall_ms'])
                    measurement['counters']={k:getattr(owner.counters,k)-before[k] for k in before
                        if k.endswith('_runs') or k in ('dispatches','status_reads','status_read_bytes','kernel_upload_bytes')}
                    cases[name]=measurement
                assert cases['threshold_edit']['counters']['gradient_runs']==0
                assert cases['threshold_edit']['counters']['suppression_runs']==0
                rows.append(dict(pattern=pattern,size=[side,side],cases=cases))
                owner.release_node('measurement')
        report=dict(device=renderer.device,gl_version=ctx.info['GL_VERSION'],memory_budget_bytes=owner.memory_budget,
                    libraries={x:importlib.metadata.version(x) for x in ('moderngl','PySide6','Pillow')},
                    results=rows,source_uploads=renderer.upload_count,image_readbacks=renderer.readback_count,
                    status_read_bytes=owner.counters.status_read_bytes,remaining_stage_bytes=owner.counters.allocated_bytes,
                    timing_note='GPU elapsed intervals include CPU dispatch feed and convergence polling gaps; not GPU busy time. Compilation/context startup excluded.')
        assert ctx.error=='GL_NO_ERROR'
        assert report['remaining_stage_bytes']==report['image_readbacks']==0
        args.output.parent.mkdir(parents=True,exist_ok=True)
        args.output.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
        for row in rows:
            print(row['pattern'],row['size'],{k:round(v['total_ms'],2) for k,v in row['cases'].items()})
        print('Wrote',args.output)
    finally:renderer.release();target.release();ctx.release()


if __name__=='__main__':main()
