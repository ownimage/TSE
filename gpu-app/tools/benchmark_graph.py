"""Hardware measurements for complete raster + GPU graph generation."""
from dataclasses import asdict,replace
from pathlib import Path
import argparse,json,random,sys,time
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import moderngl
from PIL import Image,ImageDraw
from tse_gpu.renderer import Renderer
from tse_gpu.pixel_graph import GraphSettings


def run(owner,target,job):
    started=time.perf_counter();query=owner.ctx.query(time=True);deadline=time.monotonic()+120
    with query:
        while owner.busy or owner.raster.busy:
            used=owner.raster.advance(target,64)+owner.advance(target,64)
            if time.monotonic()>deadline:raise RuntimeError('Graph benchmark timed out: '+job.stage_name)
            if not used:time.sleep(.0001)
    fence=owner.gl.fence()
    try:
        while not owner.gl.ready(fence):
            if time.monotonic()>deadline:raise RuntimeError('Graph timer timed out.')
            time.sleep(.0001)
        if job.status!='ready':raise RuntimeError(job.error)
        return dict(wall_ms=(time.perf_counter()-started)*1000,gpu_elapsed_ms=query.elapsed/1e6,
                    statistics=dict(job.result.statistics),resident_bytes=owner.raster.counters.allocated_bytes,
                    peak_bytes=owner.raster.counters.peak_bytes)
    finally:owner.gl.delete_fence(fence)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sides',type=int,nargs='+',default=[1024,2048,4096])
    parser.add_argument('--memory-budget-mib',type=int,default=3072)
    parser.add_argument('--output',type=Path,default=Path('.test-output/graph-benchmark.json'))
    args=parser.parse_args()
    ctx=moderngl.create_standalone_context(require=430);renderer=Renderer(ctx)
    target=ctx.simple_framebuffer((16,16));target.use()
    try:
        if any(x in renderer.device.lower() for x in ('llvmpipe','softpipe','software','swiftshader','gdi generic')):
            raise RuntimeError('Hardware GPU required.')
        owner=renderer.pixel_graphs;owner.raster.memory_budget=args.memory_budget_mib*1024*1024
        results=[]
        for pattern in ('clean','noise'):
            if pattern=='clean':
                image=Image.new('RGBA',(1024,1024),'black');draw=ImageDraw.Draw(image)
                draw.ellipse((91,87,891,923),fill='white');draw.polygon(((43,901),(503,141),(987,837)),fill=(90,160,210,255))
                data=image.tobytes()
            else:
                data=bytearray(random.Random(917).randbytes(1024*1024*4));data[3::4]=bytes([255])*(1024*1024)
            renderer.upload((1024,1024),data)
            run(owner,target,owner.request('warmup',(),GraphSettings((256,256))));owner.release_node('warmup')
            for side in args.sides:
                settings=GraphSettings((side,side),contrast_normalized=True,radius=5.61 if pattern=='clean' else 1.8,max_graph_batches=65536)
                row=dict(pattern=pattern,size=[side,side],settings=asdict(settings),cases={})
                checkpoint=None
                for case,value in (('initial',settings),('threshold_edit',replace(settings,low_threshold=15,high_threshold=30))):
                    owner.raster.counters.peak_bytes=owner.raster.counters.allocated_bytes
                    before_raster=asdict(owner.raster.counters);before_graph=asdict(owner.counters)
                    started=time.perf_counter();job=owner.request('measure',(),value);request_ms=(time.perf_counter()-started)*1000
                    measure=run(owner,target,job);measure.update(request_ms=request_ms,total_ms=request_ms+measure['wall_ms'])
                    measure['graph_counters']={k:getattr(owner.counters,k)-v for k,v in before_graph.items()}
                    measure['raster_runs']={k:getattr(owner.raster.counters,k)-v for k,v in before_raster.items() if k.endswith('_runs')}
                    row['cases'][case]=measure
                    if case=='initial':checkpoint=owner.checkpoint('measure')
                before=owner.counters.dispatches;started=time.perf_counter();restored=owner.restore('measure',checkpoint)
                row['checkpoint_restore_ms']=(time.perf_counter()-started)*1000
                assert restored.buffer('chain_pixels') is checkpoint.buffer('chain_pixels') and owner.counters.dispatches==before
                checkpoint.release();owner.release_node('measure');results.append(row)
                print(pattern,side,{k:round(v['total_ms'],2) for k,v in row['cases'].items()},flush=True)
        report=dict(device=renderer.device,gl_version=ctx.info['GL_VERSION'],memory_budget_bytes=owner.raster.memory_budget,
            results=results,source_uploads=renderer.upload_count,image_readbacks=renderer.readback_count,
            remaining_stage_bytes=owner.raster.counters.allocated_bytes,
            timing_note='Warm throughput, including CPU dispatch feed, status polls and allocation. GPU elapsed includes feed gaps. Qt uses two total batches/paint. Measurement graph guard is 65536; product default 16384.')
        assert report['image_readbacks']==report['remaining_stage_bytes']==0 and ctx.error=='GL_NO_ERROR'
        args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
        print('Wrote',args.output)
    finally:renderer.release();target.release();ctx.release()


if __name__=='__main__':main()
