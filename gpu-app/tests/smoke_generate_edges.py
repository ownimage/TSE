"""Generate Edges is reachable and reviewable in the main Qt application."""
from pathlib import Path
import time
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from PySide6.QtCore import Qt
from tse_gpu.app import Window,configure_opengl


configure_opengl();app=QApplication([]);window=Window();window.show()
failures=[];window.preview.failed.connect(failures.append);window.preview.neighborhood_failed.connect(failures.append)


def wait_for(predicate):
    deadline=time.monotonic()+45
    while not predicate():
        assert not failures,failures
        assert time.monotonic()<deadline,'Main Generate Edges timed out'
        app.processEvents();QTest.qWait(2)


try:
    wait_for(lambda:window.preview.renderer is not None)
    window.load_path(str(Path(__file__).with_name('fixtures')/'canny'/'detector-default-input.png'))
    QTest.mouseClick(window.generate_edges_button,Qt.LeftButton)
    dialog=window.edge_dialog;assert dialog.isVisible() and window.preview_tabs.currentIndex()==2
    dialog.width_input.setValue(160);dialog.height_input.setValue(128)
    wait_for(lambda:dialog.job is not None and dialog.job.status=='ready')
    dialog.refresh();result=dialog.accepted;r=window.preview.renderer
    assert result.statistics['chains']>0
    assert r.upload_count==1 and r.readback_count==0
    owner=r.pixel_graphs;builds=owner.counters.builds;dispatches=owner.counters.dispatches
    for i in range(dialog.stage.count()):
        dialog.stage.setCurrentIndex(i);window.preview.repaint();app.processEvents()
    dialog.region[0].setValue(.15);dialog.region[1].setValue(.1);dialog.region[2].setValue(.85);dialog.region[3].setValue(.9)
    for tab in (0,1,2):window.preview_tabs.setCurrentIndex(tab);app.processEvents()
    assert owner.counters.dispatches==dispatches and owner.counters.builds==builds
    dialog.stage.setCurrentIndex(0)
    out=Path('.test-output');out.mkdir(exist_ok=True)
    window.grab().save(str(out/'generate-edges-main.png')) # Test-only UI capture.
    dialog.grab().save(str(out/'generate-edges-dialog.png'))
    # The review tab does not enter normal full-stack export.
    edges_export=window.preview.export_image((160,128),1).tobytes()
    window.preview_tabs.setCurrentIndex(1)
    assert window.preview.export_image((160,128),1).tobytes()==edges_export
    window.preview_tabs.setCurrentIndex(2)
    QTest.mouseClick(dialog.keep,Qt.LeftButton);assert not dialog.isVisible()
    window.transform_stack.edit_selected({'offset':.1})
    assert dialog.stale and owner.counters.dispatches==dispatches and result.valid
    window.transform_stack.edit_selected({'offset':0.})
    assert not dialog.stale
    # Reopening pins the exact previous GPU version; reject restores it.
    QTest.mouseClick(window.generate_edges_button,Qt.LeftButton)
    revision=result.revision;texture=result.texture('graph');chain_buffer=result.buffer('chain_pixels')
    before=(r.neighborhood.counters.convolution_runs,r.neighborhood.counters.gradient_runs)
    dialog.low.setValue(3);dialog.high.setValue(7)
    wait_for(lambda:dialog.job.status=='ready' and dialog.accepted is not result)
    assert before==(r.neighborhood.counters.convolution_runs,r.neighborhood.counters.gradient_runs)
    QTest.mouseClick(dialog.revert,Qt.LeftButton)
    restored=dialog.accepted
    assert restored.revision==revision and restored.texture('graph') is texture and restored.buffer('chain_pixels') is chain_buffer
    assert dialog.low.value()==dialog.high.value()==1
    assert window.preview.canny_diagnostic[0] is restored
    QTest.mouseClick(window.generate_edges_button,Qt.LeftButton)
    dialog.radius.setValue(2)
    wait_for(lambda:dialog.job is not None and dialog.job.status=='pending')
    QTest.keyClick(dialog,Qt.Key_Escape)
    assert not dialog.isVisible() and dialog.accepted.revision==revision
    restored=dialog.accepted
    # Closing with a pending draft releases it in the owning context.
    QTest.mouseClick(window.generate_edges_button,Qt.LeftButton)
    dialog.radius.setValue(3)
    wait_for(lambda:dialog.job is not None and dialog.job.status=='pending')
    window.preview.makeCurrent()
    try:assert r.ctx.error=='GL_NO_ERROR'
    finally:window.preview.doneCurrent()
    window.close()
    assert not restored.valid and r.neighborhood.counters.allocated_bytes==0 and not failures
    print('Main Generate Edges smoke passed:',r.device)
finally:window.close()
