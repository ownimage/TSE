"""Explicit persistence timings; synthetic maps and pixel inspections are test-only."""
from pathlib import Path
import json,platform,sys,time
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_editor import EditorTests
from tse_gpu.drawing_file import save_drawing,read_drawing,upload_drawing
from tse_gpu.renderer import Renderer


def main():
    EditorTests.setUpClass();rows=[]
    out=Path('.test-output');out.mkdir(exist_ok=True)
    try:
        for side in (512,1024):
            case=EditorTests();case.setUp()
            try:
                s=case.open([(x,y) for y in (side//3,2*side//3) for x in range(8,side-8)],(side,side))
                s.begin_stroke(2,.5,(side-8.5,side//3+.5));s.end_stroke();case.run_editor()
                assets=[];s.make_asset(assets.append);case.run_editor();asset=assets[0]
                node=s.preview_node;case.r.commit_canny(node,asset);asset.release()
                case.r.editors.close();case.run_editor()
                path=out/f'drawing-{side}.tsecanny'
                expected=case.r.export_rgba((157,113),(node,),3);case.target.use()
                started=time.perf_counter();save_drawing(path,node,case.r.canny_result(node));save_ms=(time.perf_counter()-started)*1000
                read_bytes=case.r.drawing_io['read_bytes'];device=case.r.device;gl=case.ctx.info['GL_VERSION']
                case.r.release();case.r=Renderer(case.ctx);case.r.upload((1,1),bytes([0,0,0,255]));case.g=case.r.pixel_graphs
                started=time.perf_counter();package=read_drawing(path);read_ms=(time.perf_counter()-started)*1000
                started=time.perf_counter();loaded,result=upload_drawing(case.r,package);load_ms=(time.perf_counter()-started)*1000
                case.r.commit_canny(loaded,result);result.release()
                actual=case.r.export_rgba((157,113),(loaded,),3);case.target.use();assert actual==expected
                rows.append(dict(size=[side,side],file_bytes=path.stat().st_size,payload_read_bytes=read_bytes,
                    payload_upload_bytes=case.r.drawing_io['write_bytes'],save_ms=save_ms,read_validate_ms=read_ms,
                    gpu_restore_and_index_ms=load_ms,detector_input_runs=case.r.neighborhood.counters.input_runs,
                    graph_builds=case.g.counters.builds,line_builds=case.g.counters.line_builds,
                    retained_gpu_bytes=case.r.neighborhood.counters.allocated_bytes,
                    peak_gpu_bytes=case.r.neighborhood.counters.peak_bytes,output_identical=True))
                print(side,rows[-1],flush=True)
            finally:case.tearDown()
        report=dict(platform=platform.platform(),python=platform.python_version(),device=device,gl_version=gl,results=rows,
            note='Explicit synchronous save/read/upload only. GPU restores structural records and rebuilds disposable spatial indices; no detection, graph cleanup or fitting. Synthetic two-line maps include an authored endpoint edit. Timings include compression and owner-context transfers; not interactive frame latency.',
            larger_grids='2048² and 4096² graph generation exceed the existing shared 256 MiB budget. Loading also reserves retained drawings/history and the fixed editor arena; failure retains the prior drawing.')
        Path('docs/canny/step-7-benchmark.json').write_text(json.dumps(report,indent=2)+'\n')
    finally:EditorTests.tearDownClass()


if __name__=='__main__':main()
