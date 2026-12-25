"""Measure generation, tolerance refits and preference-only refits on real GL."""
from dataclasses import asdict,replace
from pathlib import Path
import json,sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import moderngl
from PIL import Image
from tse_gpu.renderer import Renderer
from tse_gpu.pixel_graph import GraphSettings
from benchmark_graph import run


def main():
    ctx=moderngl.create_standalone_context(require=430);r=Renderer(ctx)
    target=ctx.simple_framebuffer((16,16));target.use()
    try:
        image=Image.open(Path(__file__).resolve().parents[1]/'tests/fixtures/canny/detector-default-input.png').convert('RGBA')
        r.upload(image.size,image.tobytes());g=r.pixel_graphs;rows=[]
        for side in (256,512):
            settings=GraphSettings((side,side));row={'size':[side,side],'cases':{}}
            for name,value in (('initial',settings),('line_tolerance',replace(settings,line_tolerance=.7)),
                               ('curve_preference',replace(settings,line_tolerance=.7,curve_preference=1.8))):
                g.raster.counters.peak_bytes=g.raster.counters.allocated_bytes
                before=asdict(g.counters);rbefore=asdict(g.raster.counters)
                job=g.request('measure',(),value);m=run(g,target,job)
                m['graph_counters']={k:getattr(g.counters,k)-v for k,v in before.items()}
                m['raster_runs']={k:getattr(g.raster.counters,k)-v for k,v in rbefore.items() if k.endswith('_runs')}
                row['cases'][name]=m;print(side,name,round(m['wall_ms'],2),flush=True)
            g.release_node('measure');rows.append(row)
        report=dict(device=r.device,gl_version=ctx.info['GL_VERSION'],memory_budget_bytes=g.raster.memory_budget,
            results=rows,source_uploads=r.upload_count,image_readbacks=r.readback_count,
            remaining_bytes=g.raster.counters.allocated_bytes,
            timing_note='Warm application throughput in one context, 64 dispatches per feed; elapsed query includes CPU feed gaps. Qt submits two total batches per paint. First case includes first-use driver compilation.')
        assert report['remaining_bytes']==report['image_readbacks']==0 and ctx.error=='GL_NO_ERROR'
        destination=Path('docs/canny/step-4-benchmark.json');destination.write_text(json.dumps(report,indent=2)+'\n')
    finally:r.release();target.release();ctx.release()


if __name__=='__main__':main()
