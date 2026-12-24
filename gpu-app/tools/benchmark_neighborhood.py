"""Measure step 1 on a real GL 4.3 GPU; no image data is read back."""
from dataclasses import asdict, replace
from pathlib import Path
import argparse
import importlib.metadata
import json
import sys
import time

# Allow invocation from gpu-app/ or the repository root without installing a package.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import moderngl
from tse_gpu.renderer import Renderer
from tse_gpu.neighborhood import NeighborhoodSettings
from tse_gpu.transforms import Wrap, Crop


def run(owner, target, job):
    started = time.perf_counter()
    query = owner.ctx.query(time=True)
    with query:
        owner.advance(target, max_batches=job.tile_count*3+1)
    # Fence after query-end so reading the tiny timing result is already ready.
    fence = owner.gl.fence()
    deadline = time.monotonic()+30
    try:
        while owner.busy or not owner.gl.ready(fence):
            owner.advance(target, max_batches=32)
            if time.monotonic() > deadline:
                raise RuntimeError('GPU benchmark timed out.')
            time.sleep(.0001)
        if job.status != 'ready':
            raise RuntimeError(job.error)
        return dict(wall_ms=(time.perf_counter()-started)*1000, gpu_elapsed_ms=query.elapsed/1e6)
    finally:
        owner.gl.delete_fence(fence)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=Path('.test-output/neighborhood-benchmark.json'))
    parser.add_argument('--sides', type=int, nargs='+', default=[1024,2048,4096])
    parser.add_argument('--memory-budget-mib', type=int, default=512,
                        help='Diagnostic budget (production default is 256 MiB).')
    args = parser.parse_args()
    ctx = moderngl.create_standalone_context(require=430)
    renderer = Renderer(ctx)
    target = ctx.simple_framebuffer((32,32))
    target.use()
    try:
        if any(s in renderer.device.lower() for s in ('llvmpipe','softpipe','software','gdi generic','swiftshader')):
            raise RuntimeError('A hardware GPU is required for this benchmark.')
        renderer.upload((256,256), bytes([40,100,200,255,200,70,20,128])*32768)
        stages = renderer.neighborhood
        # Measurement only: allow a 16 MP result plus a replacement blur draft.
        stages.memory_budget = args.memory_budget_mib*1024*1024
        prefix = (Wrap(.1),Crop(.1,.2,.9,.8))
        warmup = stages.request('warmup',prefix,NeighborhoodSettings((256,256)))
        run(stages,target,warmup)
        stages.release_node('warmup')
        rows = []
        for side in args.sides:
            settings = NeighborhoodSettings((side,side))
            stages.counters.peak_bytes = stages.counters.allocated_bytes
            before = asdict(stages.counters)
            started = time.perf_counter()
            job = stages.request('benchmark',prefix,settings)
            request_ms = (time.perf_counter()-started)*1000
            initial = run(stages,target,job)
            initial['request_ms'] = request_ms
            initial['total_ms'] = request_ms+initial['wall_ms']
            initial['resident_bytes'] = stages.counters.allocated_bytes
            initial['peak_bytes'] = stages.counters.peak_bytes
            started = time.perf_counter()
            job = stages.request('benchmark',prefix,replace(settings,radius=2.,kernel_width=9))
            request_ms = (time.perf_counter()-started)*1000
            edited = run(stages,target,job)
            edited['request_ms'] = request_ms
            edited['total_ms'] = request_ms+edited['wall_ms']
            edited['peak_bytes'] = stages.counters.peak_bytes
            runs = {name:getattr(stages.counters,name)-before[name] for name in
                    ('input_runs','luminance_runs','convolution_runs','dispatches','kernel_upload_bytes')}
            rows.append(dict(size=[side,side],initial=initial,gaussian_edit=edited,counters=runs))
            stages.release_node('benchmark')
        report = dict(device=renderer.device, gl_version=ctx.info['GL_VERSION'],
                      libraries={name:importlib.metadata.version(name) for name in ('moderngl','PySide6','Pillow')},
                      capabilities=asdict(renderer.compute_capabilities), results=rows,
                      source_uploads=renderer.upload_count, source_upload_bytes=renderer.upload_bytes,
                      image_readbacks=renderer.readback_count, shader_builds=stages.counters.shader_builds,
                      remaining_stage_bytes=stages.counters.allocated_bytes)
        assert ctx.error == 'GL_NO_ERROR'
        args.output.parent.mkdir(parents=True,exist_ok=True)
        args.output.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
        print(json.dumps(report,indent=2))
    finally:
        renderer.release()
        target.release()
        ctx.release()


if __name__ == '__main__':
    main()
