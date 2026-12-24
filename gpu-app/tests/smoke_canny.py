"""Raster Canny workbench in Qt's actual GL context; no silent GPU skips."""
from pathlib import Path
import time
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from tse_gpu.app import configure_opengl
from tse_gpu.canny_diagnostics import CannyDiagnostics


configure_opengl()
app=QApplication([])
window=CannyDiagnostics();window.show()
failures=[]
window.preview.failed.connect(failures.append)
window.preview.neighborhood_failed.connect(failures.append)


def wait_for(predicate):
    deadline=time.monotonic()+30
    while not predicate():
        assert not failures,failures
        assert time.monotonic()<deadline,'Qt Canny job timed out'
        app.processEvents();QTest.qWait(2)


try:
    wait_for(lambda:window.preview.renderer is not None)
    window.width_input.setValue(269);window.height_input.setValue(263)
    window.load_path(Path(__file__).with_name('fixtures')/'canny'/'detector-default-input.png')
    wait_for(lambda:window.job is not None and window.job.status=='ready')
    window.refresh()
    preview=window.preview;renderer=preview.renderer;stages=renderer.neighborhood
    accepted=window.accepted
    assert accepted and accepted.valid
    before=(stages.counters.input_runs,stages.counters.convolution_runs,stages.counters.gradient_runs,stages.counters.suppression_runs)
    writes=stages.counters.dispatches
    for i in range(window.stage.count()):
        window.stage.setCurrentIndex(i);preview.repaint();app.processEvents()
    window.region[0].setValue(.2);window.region[1].setValue(.1)
    window.region[2].setValue(.8);window.region[3].setValue(.7)
    window.resize(1200,800);preview.repaint();app.processEvents()
    assert stages.counters.dispatches==writes
    # Multiple changes in one event batch produce one draft using the final values.
    generation=stages.generation
    window.low.setValue(2);window.low.setValue(3);window.high.setValue(10)
    wait_for(lambda:window.job.status=='ready' and window.accepted is not accepted)
    assert stages.generation==generation+1
    assert before==(stages.counters.input_runs,stages.counters.convolution_runs,stages.counters.gradient_runs,stages.counters.suppression_runs)
    accepted=window.accepted
    window.normalize.setChecked(True)
    wait_for(lambda:window.job.status=='pending' and window.job.stages[window.job.stage]=='connectivity')
    window.cancel.click()
    wait_for(lambda:not stages.busy)
    assert window.job.status=='cancelled' and accepted.valid and window.accepted is accepted
    assert preview.canny_diagnostic[0] is accepted
    # An over-budget latest request cancels the obsolete draft, retaining display.
    window.radius.setValue(3)
    wait_for(lambda:window.job.status=='pending')
    stages.memory_budget=stages.counters.allocated_bytes
    window.width_input.setValue(2048);window.height_input.setValue(2048)
    wait_for(lambda:bool(window.request_error))
    wait_for(lambda:not stages.busy)
    assert window.job.status=='cancelled' and accepted.valid
    assert preview.canny_diagnostic[0] is accepted
    stages.memory_budget=256*1024*1024
    window.width_input.setValue(269);window.height_input.setValue(263)
    assert renderer.upload_count==1 and renderer.readback_count==0
    assert stages.counters.status_read_bytes==4*stages.counters.status_reads
    preview.makeCurrent()
    try:assert renderer.ctx.error=='GL_NO_ERROR'
    finally:preview.doneCurrent()
    window.normalize.setChecked(False);window.radius.setValue(2)
    wait_for(lambda:window.job.status=='pending')
    window.close()
    assert window.job.status=='cancelled' and stages.counters.allocated_bytes==0
    assert not accepted.valid and not failures
    print('Qt raster Canny smoke passed:',renderer.device)
finally:window.close()
