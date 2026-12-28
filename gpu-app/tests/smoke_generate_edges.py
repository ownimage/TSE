"""Canny owns generation, pixel output and graph review in the actual Qt app."""
from pathlib import Path
import time
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from PySide6.QtCore import Qt
from tse_gpu.app import Window,configure_opengl
from tse_gpu.transforms import CannyEdge,Wrap

configure_opengl();app=QApplication([]);window=Window(settings_dir=Path('.test-output')/'settings'/'smoke_generate_edges');window.show()
failures=[];window.preview.failed.connect(failures.append);window.preview.neighborhood_failed.connect(failures.append)

def wait_for(predicate):
    deadline=time.monotonic()+45
    while not predicate():
        assert not failures,failures
        assert time.monotonic()<deadline,'Canny transform generation timed out'
        app.processEvents();QTest.qWait(2)

def add_canny():
    controls=window.transform_stack
    controls.type_picker.setCurrentIndex(controls.type_picker.findText(CannyEdge.title))
    QTest.mouseClick(controls.add_button,Qt.LeftButton)
    return controls.selected_canny()

try:
    wait_for(lambda:window.preview.renderer is not None)
    window.load_path(str(Path(__file__).with_name('fixtures')/'canny'/'detector-default-input.png'))
    controls=window.transform_stack;r=window.preview.renderer
    assert not window.generate_edges_action.isEnabled()
    controls.type_picker.setCurrentIndex(controls.type_picker.findData(Wrap));controls.add_button.click()
    a=add_canny();assert controls.canny_generate_button.isVisible() and window.generate_edges_action.isEnabled()
    before=window.preview.export_image((160,128),1).tobytes()
    QTest.mouseClick(controls.canny_generate_button,Qt.LeftButton)
    dialog=window.canny_dialogs[a.drawing_id]
    assert dialog.isVisible() and window.graph_review_id==a.drawing_id
    dialog.width_input.setValue(160);dialog.height_input.setValue(128)
    wait_for(lambda:not dialog.coalesce.isActive() and dialog.job is not None and dialog.job.status=='ready');dialog.refresh()
    draft=dialog.accepted;assert draft.statistics['chains']>0 and r.canny_result(a) is None
    assert window.preview.export_image((160,128),1).tobytes()==before
    owner=r.pixel_graphs;dispatches=owner.counters.dispatches
    for i in range(dialog.stage.count()):
        dialog.stage.setCurrentIndex(i);window.preview.repaint();app.processEvents()
    assert draft.statistics['fit_segments']>0 and draft.statistics['fit_curves']>0
    graph=draft.buffer('chain_pixels');lines=draft.buffer('line_segments')
    runs=(r.neighborhood.counters.convolution_runs,r.neighborhood.counters.gradient_runs)
    line_builds=owner.counters.line_builds
    dialog.preference.setValue(1.8)
    wait_for(lambda:dialog.job is not None and dialog.job.status=='ready');dialog.refresh()
    draft=dialog.accepted
    assert draft.buffer('chain_pixels') is graph and draft.buffer('line_segments') is lines
    assert owner.counters.line_builds==line_builds
    assert runs==(r.neighborhood.counters.convolution_runs,r.neighborhood.counters.gradient_runs)
    dialog.preference.setValue(1.2)
    wait_for(lambda:not dialog.coalesce.isActive() and dialog.job is not None and dialog.job.status=='ready');dialog.refresh();draft=dialog.accepted
    assert draft.buffer('chain_pixels') is graph
    dispatches=owner.counters.dispatches
    dialog.region[0].setValue(.15);dialog.region[1].setValue(.1)
    assert owner.counters.dispatches==dispatches
    dialog.stage.setCurrentIndex(dialog.stage.findData('fit_controls'))
    out=Path('.test-output');out.mkdir(exist_ok=True)
    dialog.grab().save(str(out/'generate-edges-dialog.png'))
    window.grab().save(str(out/'fitted-curves-main.png'))
    QTest.mouseClick(dialog.keep,Qt.LeftButton)
    assert not dialog.isVisible() and window.graph_review_id is None
    a=controls.selected_canny();result=r.canny_result(a);assert result and result.revision==draft.revision
    applied=window.preview.export_image((160,128),1).tobytes();assert applied!=before
    assert a.generation.size==(160,128)
    window.grab().save(str(out/'generate-edges-main.png'))
    QTest.mouseClick(controls.canny_review_button,Qt.LeftButton)
    assert window.graph_review_id==a.drawing_id and window.preview.canny_diagnostic[0] is result
    assert window.preview.export_image((160,128),1).tobytes()==applied
    QTest.mouseClick(controls.canny_generate_button,Qt.LeftButton)
    revision=result.revision;texture=result.texture('graph');chain_buffer=result.buffer('chain_pixels')
    counts=(r.neighborhood.counters.convolution_runs,r.neighborhood.counters.gradient_runs)
    dialog.low.setValue(3);dialog.high.setValue(7)
    wait_for(lambda:dialog.job is not None and dialog.job.status=='ready');dialog.refresh()
    assert counts==(r.neighborhood.counters.convolution_runs,r.neighborhood.counters.gradient_runs)
    assert r.canny_result(a) is result
    QTest.keyClick(dialog,Qt.Key_Escape)
    restored=r.canny_result(a)
    assert restored.revision==revision and restored.texture('graph') is texture and restored.buffer('chain_pixels') is chain_buffer
    assert dialog.low.value()==dialog.high.value()==1 and controls.selected_canny().generation.low_threshold==1
    # Equal integer thresholds share the graph, while precise UI values survive Apply.
    cached_dispatches=owner.counters.dispatches
    QTest.mouseClick(controls.canny_generate_button,Qt.LeftButton)
    dialog.low.setValue(1.1);dialog.high.setValue(1.1)
    wait_for(lambda:dialog.job is not None and dialog.job.status=='ready');dialog.refresh();dialog.keep.click()
    assert controls.selected_canny().generation.low_threshold==1.1
    assert controls.selected_canny().generation.high_threshold==1.1 and owner.counters.dispatches==cached_dispatches
    result=r.canny_result(a)
    assert result.revision==revision and result.texture('graph') is texture
    dispatches=owner.counters.dispatches
    controls.type_picker.setCurrentIndex(controls.type_picker.findText(Wrap.title));controls.add_button.click()
    controls.edit_selected({'offset':.2});app.processEvents()
    assert not r.canny_stale(a,window.canny_prefix(a.drawing_id)) and owner.counters.dispatches==dispatches
    controls.list.setCurrentRow(0);controls.edit_selected({'offset':.1});controls.list.setCurrentRow(1)
    assert r.canny_stale(a,window.canny_prefix(a.drawing_id)) and controls.canny_keep_button.isVisible()
    QTest.mouseClick(controls.canny_keep_button,Qt.LeftButton)
    assert not r.canny_stale(a,window.canny_prefix(a.drawing_id)) and r.canny_result(a) is result
    controls.list.item(1).setCheckState(Qt.Unchecked);app.processEvents()
    assert not controls.nodes[1].enabled and r.canny_result(a) is result
    controls.list.item(1).setCheckState(Qt.Checked)
    controls.down_button.click();assert controls.selected_canny().drawing_id==a.drawing_id
    controls.up_button.click();controls.reset_button.click()
    assert controls.selected_canny().drawing_id==a.drawing_id and r.canny_result(a) is result
    b=add_canny();assert b.drawing_id!=a.drawing_id
    QTest.mouseClick(controls.canny_generate_button,Qt.LeftButton)
    other=window.canny_dialogs[b.drawing_id];other.width_input.setValue(80);other.height_input.setValue(64)
    wait_for(lambda:other.job is not None and other.job.status=='ready');other.refresh();other.keep.click()
    b=controls.selected_canny();assert r.canny_result(b) is not result and b.generation.size==(80,64)
    assert r.canny_result(a) is result
    QTest.mouseClick(controls.canny_generate_button,Qt.LeftButton);other.radius.setValue(2)
    wait_for(lambda:other.job is not None and other.job.status=='pending')
    QTest.keyClick(other,Qt.Key_Escape)
    controls.remove_button.click();assert b.drawing_id not in window.canny_dialogs and r.canny_result(b) is None
    controls.list.setCurrentRow(1);QTest.mouseClick(controls.canny_discard_button,Qt.LeftButton)
    assert r.canny_result(a) is None and a.drawing_id not in window.canny_dialogs
    assert r.upload_count==1 and not failures
    QTest.mouseClick(controls.canny_generate_button,Qt.LeftButton)
    closing=window.canny_dialogs[a.drawing_id];closing.radius.setValue(2)
    wait_for(lambda:closing.job is not None and closing.job.status=='pending')
    pending=closing.job
    window.preview.makeCurrent()
    try:assert r.ctx.error=='GL_NO_ERROR'
    finally:window.preview.doneCurrent()
    window.close();assert pending.status=='cancelled' and r.neighborhood.counters.allocated_bytes==0
    print('Canny transform generation smoke passed:',r.device)
finally:window.close()
