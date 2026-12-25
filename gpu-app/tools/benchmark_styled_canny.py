"""Real-GPU styled Canny generation and width-independent query measurements."""
from dataclasses import replace
from pathlib import Path
import json,sys,time
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import moderngl
from PIL import Image
from tse_gpu.renderer import Renderer
from tse_gpu.transforms import CannyEdge
from tse_gpu.pixel_graph import GraphSettings
from tests.geometry_fixtures import authored
from benchmark_graph import run


def measure(r,target,node,samples=1,gpu_query=True):
    # Warm compilation and uniforms before measuring the actual drawing query.
    r.draw(target,target.size,(node,),samples)
    warm=r.neighborhood.gl.fence()
    while not r.neighborhood.gl.ready(warm):time.sleep(.0001)
    r.neighborhood.gl.delete_fence(warm)
    query=r.ctx.query(time=True) if gpu_query else None;start=time.perf_counter()
    if query:
        with query:r.draw(target,target.size,(node,),samples)
    else:r.draw(target,target.size,(node,),samples)
    fence=r.neighborhood.gl.fence()
    try:
        while not r.neighborhood.gl.ready(fence):time.sleep(.0001)
        wall=(time.perf_counter()-start)*1000
        pixel=target.read(viewport=(target.size[0]//2,target.size[1]//2,1,1),components=4)
        return dict(size=list(target.size),samples_per_axis=samples,wall_ms=wall,
            gpu_ms=query.elapsed/1e6 if query else None,validation_center_pixel=list(pixel),resident_payload_bytes=r.neighborhood.counters.allocated_bytes)
    finally:r.neighborhood.gl.delete_fence(fence)


def main():
    ctx=moderngl.create_standalone_context(require=430);r=Renderer(ctx)
    target=ctx.simple_framebuffer((1024,1024));target.use()
    try:
        image=Image.open(Path(__file__).parents[1]/'tests/fixtures/canny/detector-default-input.png').convert('RGBA')
        r.upload(image.size,image.tobytes());g=r.pixel_graphs;node=CannyEdge()
        job=g.request(node.drawing_id,(),GraphSettings((512,512)))
        generation=run(g,target,job);r.commit_canny(node,job.result)
        rows={}
        for name,styled in (('default',node),('wide',replace(node,medium_width=10,thick_width=10)),
                            ('shadow',replace(node,show_shadow=True,shadow_width=3,shadow_color=(.5,.5,.5,.5)))):
            rows[name]=measure(r,target,styled,2)
        index=job.result.buffer('geometry_data');dispatches=g.counters.dispatches
        rows['default_4x4']=measure(r,target,node,4)
        assert index is job.result.buffer('geometry_data') and g.counters.dispatches==dispatches
        r.remove_canny(node.drawing_id)
        crowded=ctx.simple_framebuffer((512,512));crowded.use()
        try:
            node=CannyEdge(medium_width=10,end_shape=0)
            chains=[dict(segments=[((.01,.5),None,(.99,.5))],pixels=1) for _ in range(1031)]
            chains[-1]['pixels']=25
            result,_=authored(r,crowded,node,chains)
            overlap={name:measure(r,crowded,styled,gpu_query=False) for name,styled in
                (('all_visible',node),('only_last_visible',replace(node,short_length=10)))}
            assert all(v['validation_center_pixel']==[0,0,0,255] for v in overlap.values())
            r.remove_canny(node.drawing_id)
        finally:crowded.release();target.use()
        r.canny_styles.collect()
        report=dict(device=r.device,gl_version=ctx.info['GL_VERSION'],memory_budget_bytes=g.raster.memory_budget,
            generation_512=generation,draws=rows,overlap_1031=overlap,
            source_uploads=r.upload_count,image_readbacks=r.readback_count,
            style_write_bytes=r.canny_styles.write_bytes,
            timing_note='Warm single completed draw, including N*N analytic samples per final pixel. Warmup completes before timing. Small overlap cases use completed-draw wall time; their GPU timer returned sub-resolution values. Final framebuffer/driver allocations are separate from the shared Canny payload budget. One RGBA validation pixel is read after timing each case; there is no full-image readback.')
        assert r.readback_count==0 and ctx.error=='GL_NO_ERROR'
        destination=Path('docs/canny/step-5-benchmark.json');destination.write_text(json.dumps(report,indent=2)+'\n')
        print(json.dumps(dict(draws=rows,overlap=overlap),indent=2))
    finally:r.release();target.release();ctx.release()


if __name__=='__main__':main()
