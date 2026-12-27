"""GPU editor memory/timing capture; synthetic injection is test-only."""
from pathlib import Path
import json,sys,time
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_editor import EditorTests


def main():
    EditorTests.setUpClass();rows=[]
    try:
        for side in (512,1024):
            case=EditorTests();case.setUp()
            try:
                start=time.perf_counter()
                s=case.open([(x,y) for y in (side//3,2*side//3) for x in range(8,side-8)],(side,side))
                elapsed=(time.perf_counter()-start)*1000;owner=case.r.editors
                initial_arena=owner.arena.used;unchanged=s.version.components[max(s.version.components)]
                peak=s.owner.raster.counters;peak.peak_bytes=peak.allocated_bytes
                times=[];sizes=[]
                for _ in range(20):
                    start=time.perf_counter();s.begin_stroke(2,.5,(side-8.5,side//3+.5));s.end_stroke();case.run_editor()
                    times.append((time.perf_counter()-start)*1000)
                    entry=s.history[-1];sizes.append(dict(pixel_delta_bytes=entry.delta.buffer.bytes,cache_delta_bytes=entry.cache.buffer.bytes))
                    assert s.version.components[unchanged.key] is unchanged
                timings={}
                for redo in (False,True):
                    start=time.perf_counter();s.restore(redo);case.run_editor();timings['redo_ms' if redo else 'undo_ms']=(time.perf_counter()-start)*1000
                row=dict(size=[side,side],active_pixels=s.version.active_pixels,chains=s.version.chains,segments=s.version.segments,
                    open_and_generation_ms=elapsed,gestures=len(times),gesture_ms_min=min(times),gesture_ms_mean=sum(times)/len(times),gesture_ms_max=max(times),
                    delta_sizes=sizes,history_delta_bytes=s.history_bytes,full_map_bytes=4*side*side,per_gesture_map_snapshots=0,
                    geometry_arena_capacity_bytes=owner.arena.payload.bytes,geometry_arena_initial_bytes=initial_arena,geometry_arena_retained_bytes=owner.arena.used,
                    resident_payload_bytes=peak.allocated_bytes,peak_payload_bytes=peak.peak_bytes,**timings)
                rows.append(row);print(side,row['history_delta_bytes'],row['geometry_arena_retained_bytes'],round(row['gesture_ms_mean'],2),flush=True)
                device=case.r.device;gl=case.ctx.info['GL_VERSION']
            finally:case.tearDown()
        report=dict(device=device,gl_version=gl,memory_budget_bytes=256*1024*1024,results=rows,
            larger_grids='2048² and 4096² graph generation exceed the existing 256 MiB shared payload budget; no editor fallback is supplied.',
            timing_note='Warm throughput with 32 dispatches per feed, including fences/status reads and component fitting. Qt schedules two total batches per paint; these are not Qt interaction-latency measurements. Synthetic authored masks are uploaded only by this test harness.',
            limitation='Affected connected components retain replacement geometry in the bounded arena. This is not byte-delta compression of all derived geometry. Unchanged components remain shared. Map/cache undo records are sparse.')
        Path('docs/canny/step-6-benchmark.json').write_text(json.dumps(report,indent=2)+'\n')
    finally:EditorTests.tearDownClass()


if __name__=='__main__':main()
