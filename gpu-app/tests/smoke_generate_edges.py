"""Canny owns generation, pixel output and graph review in the actual Qt app."""
from pathlib import Path
import time
from PySide6.QtWidgets import QApplication,QMessageBox
from PySide6.QtTest import QTest
from PySide6.QtCore import Qt,QPoint
import struct
from tse_gpu.app import Window,configure_opengl
from tse_gpu.transforms import CannyEdge,Wrap

configure_opengl();app=QApplication([]);window=Window(settings_dir=Path('.test-output')/'settings'/'smoke_generate_edges');window.show()
failures=[];window.preview.failed.connect(failures.append);window.preview.neighborhood_failed.connect(failures.append)

def fail_message(parent,title,message):raise AssertionError(f'{title}: {message}')
QMessageBox.critical=fail_message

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

def ready():
    wait_for(lambda:not dialog.coalesce.isActive() and dialog.job is not None and dialog.job.status=='ready')
    dialog.refresh()

def map_drawing(panel):
    wait_for(lambda:not panel.coalesce.isActive() and panel.job and panel.job.status=='ready');panel.refresh()
    panel.continue_button.click()
    wait_for(lambda:not panel.coalesce.isActive() and panel.job and panel.job.status=='ready');panel.refresh()

def input_picture():
    app.processEvents();window.preview.repaint();frame=window.preview.grabFramebuffer();rect=window.preview.before_overlay.image_rect
    sx,sy=frame.width()/window.preview.width(),frame.height()/window.preview.height()
    return rect,frame.copy(round(rect.x()*sx),round(rect.y()*sy),round(rect.width()*sx),round(rect.height()*sy))

def switch_editors(fields):
    job=dialog.job;dispatches=r.neighborhood.counters.dispatches
    for field in fields:
        value=field.value();dialog.scroll.ensureWidgetVisible(field);app.processEvents()
        QTest.mouseClick(field.mode_button,Qt.LeftButton);app.processEvents()
        assert field.spinner.isHidden() and not field.slider_page.isHidden()
        assert field.slider.value()==round(value*field.SCALE) and field.value()==value
        QTest.mouseClick(field.mode_button,Qt.LeftButton);app.processEvents()
        assert not field.spinner.isHidden() and field.slider_page.isHidden() and field.value()==value
    assert dialog.job is job and not dialog.coalesce.isActive()
    assert r.neighborhood.counters.dispatches==dispatches

try:
    wait_for(lambda:window.preview.renderer is not None)
    window.load_path(str(Path(__file__).with_name('fixtures')/'canny'/'detector-default-input.png'))
    controls=window.transform_stack;r=window.preview.renderer
    assert not window.generate_edges_action.isEnabled()
    controls.type_picker.setCurrentIndex(controls.type_picker.findData(Wrap));controls.add_button.click()
    a=add_canny();assert controls.canny_generate_button.isVisible() and window.generate_edges_action.isEnabled()
    before=window.preview.export_image((160,128),1).tobytes()
    normal_rect,normal_input=input_picture()
    QTest.mouseClick(controls.canny_generate_button,Qt.LeftButton)
    dialog=window.canny_dialogs[a.drawing_id]
    assert dialog.isVisible() and window.graph_review_id==a.drawing_id
    assert not dialog.isWindow() and not window.controls_panel.isVisible()
    assert window.preview.comparison_panel is dialog and dialog.phase=='raster'
    dialog.width_input.setValue(160);dialog.height_input.setValue(128)
    dialog.preview_limit.setValue(64);ready()
    assert dialog.raw_result and dialog.accepted is None and r._pixel_graphs is None
    assert dialog.raw_result.settings.size[0]<160 and dialog.raw_result.settings.size[1]<128
    assert not dialog.fit_group.isVisible() and not dialog.keep.isVisible()
    full_rect,full_input=input_picture()
    assert full_rect==normal_rect and full_input==normal_input,(normal_rect,full_rect,normal_input.size(),full_input.size(),full_input==normal_input)
    assert dialog.selection_overlay.isVisible()
    switch_editors((dialog.width_input,dialog.height_input,dialog.radius,dialog.kernel,dialog.low,dialog.high,
        dialog.preview_limit,dialog.x_input,dialog.y_input))
    assert dialog.radius.slider.minimum()==1001 and dialog.kernel.SCALE==1
    dialog.width_input.setValue(320);dialog.height_input.setValue(192);ready()
    changed_rect,changed_input=input_picture()
    assert changed_rect==normal_rect and changed_input==normal_input
    dialog.width_input.setValue(160);dialog.height_input.setValue(128);ready()
    # Move the outline in full-image coordinates, without changing the image.
    outline=dialog.selection_overlay.selection_rect
    start=outline.center().toPoint();delta=QPoint(25,19)
    QTest.mousePress(window.preview,Qt.LeftButton,Qt.NoModifier,start)
    QTest.mouseMove(window.preview,start+delta)
    QTest.mouseRelease(window.preview,Qt.LeftButton,Qt.NoModifier,start+delta);ready()
    assert dialog.x_input.value()==round(delta.x()*160/full_rect.width())
    assert dialog.y_input.value()==round(delta.y()*128/full_rect.height())
    assert input_picture()[1]==normal_input
    start=dialog.view_rects[-1].center().toPoint()
    QTest.mousePress(window.preview,Qt.LeftButton,Qt.NoModifier,start)
    QTest.mouseMove(window.preview,start-QPoint(12,9))
    QTest.mouseRelease(window.preview,Qt.LeftButton,Qt.NoModifier,start-QPoint(12,9));ready()
    assert dialog.x_input.value()>0 and dialog.y_input.value()>0
    counts=(r.neighborhood.counters.convolution_runs,r.neighborhood.counters.gradient_runs)
    dialog.low.mode_button.click();dialog.low.slider.setValue(3*dialog.low.SCALE)
    dialog.high.spinner.setValue(7);ready();dialog.low.mode_button.click()
    assert dialog.low.value()==3 and dialog.high.slider.value()==7*dialog.high.SCALE
    assert counts==(r.neighborhood.counters.convolution_runs,r.neighborhood.counters.gradient_runs)
    dialog.low.setValue(1);dialog.high.setValue(1);ready()
    dialog.normalize.setChecked(True);ready();dialog.normalize.setChecked(False);ready()
    dialog.radius.setValue(4);ready();dialog.radius.setValue(5.61);ready()
    dialog.kernel.setValue(11);ready();dialog.kernel.setValue(13);ready()
    # Pan to the opposite corner and independently compare every screen pixel
    # with the GPU raw map. This also checks top-left origins and HiDPI scaling.
    dialog.x_input.setValue(96);dialog.y_input.setValue(64);ready();window.preview.repaint()
    frame=window.preview.grabFramebuffer();rect=dialog.view_rects[-1]
    sx=frame.width()/window.preview.width();sy=frame.height()/window.preview.height()
    assert round(rect.width()*sx)==64 and round(rect.height()*sy)==64
    raw=dialog.raw_result;rw,rh=raw.settings.size
    pixels=window.preview.in_context(lambda:struct.unpack(f'{rw*rh}I',raw.texture('edges').read()))
    vx,vy,_,_=dialog.raw_visible;bx,by,_,_=dialog.raw_bounds
    for y in range(64):
        for x in range(64):
            expected=255 if pixels[(rh-1-(vy-by+y))*rw+vx-bx+x] else 0
            c=frame.pixelColor(round(rect.x()*sx)+x,round(rect.y()*sy)+y)
            assert (c.red(),c.green(),c.blue())==(expected,)*3
    # Filling the output changes only display scaling. Nearest texel fetches
    # preserve the existing binary pixels, with no detector or graph work.
    job=dialog.job;dispatches=r.neighborhood.counters.dispatches;raw_id=raw.texture('edges').glo
    dialog.scroll.ensureWidgetVisible(dialog.fill_preview);app.processEvents()
    QTest.mouseClick(dialog.fill_preview,Qt.LeftButton);app.processEvents();window.preview.repaint()
    enlarged=window.preview.grabFramebuffer();scaled=dialog.view_rects[-1]
    pw,ph=round(scaled.width()*sx),round(scaled.height()*sy)
    area=window.preview.image_viewports((enlarged.width(),enlarged.height()))[-1]
    assert pw>64 and ph>64 and (pw,ph)==area[2:]
    for y in range(0,ph,17):
        for x in range(0,pw,17):
            px,py=int((x+.5)*64/pw),int((y+.5)*64/ph)
            expected=255 if pixels[(rh-1-(vy-by+py))*rw+vx-bx+px] else 0
            c=enlarged.pixelColor(round(scaled.x()*sx)+x,round(scaled.y()*sy)+y)
            assert (c.red(),c.green(),c.blue())==(expected,)*3
    assert dialog.job is job and dialog.raw_result.texture('edges').glo==raw_id
    assert not dialog.coalesce.isActive() and r.neighborhood.counters.dispatches==dispatches
    assert input_picture()[1]==normal_input
    out=Path('.test-output');out.mkdir(exist_ok=True);window.grab().save(str(out/'raw-canny-filled.png'))
    QTest.mouseClick(dialog.fill_preview,Qt.LeftButton);app.processEvents();window.preview.repaint()
    assert r._pixel_graphs is None and r.canny_result(a) is None
    out=Path('.test-output');out.mkdir(exist_ok=True);window.grab().save(str(out/'raw-canny-main.png'))
    map_drawing(dialog)
    assert not dialog.selection_overlay.isVisible()
    switch_editors((dialog.tolerance,dialog.preference,*dialog.region))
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
    ready()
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
    assert window.controls_panel.isVisible() and window.preview.generation_scene is None
    a=controls.selected_canny();result=r.canny_result(a);assert result and result.revision==draft.revision
    applied=window.preview.export_image((160,128),1).tobytes();assert applied!=before
    assert a.generation.size==(160,128)
    window.grab().save(str(out/'generate-edges-main.png'))
    QTest.mouseClick(controls.canny_review_button,Qt.LeftButton)
    assert window.graph_review_id==a.drawing_id and window.preview.canny_diagnostic[0] is result
    assert window.preview.export_image((160,128),1).tobytes()==applied
    dialog.reject();QTest.mouseClick(controls.canny_generate_button,Qt.LeftButton);ready()
    revision=result.revision;texture=result.texture('graph');chain_buffer=result.buffer('chain_pixels')
    counts=(r.neighborhood.counters.convolution_runs,r.neighborhood.counters.gradient_runs)
    dialog.low.setValue(3);dialog.high.setValue(7)
    ready()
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
    map_drawing(dialog);dialog.keep.click()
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
    map_drawing(other);other.keep.click()
    b=controls.selected_canny();assert r.canny_result(b) is not result and b.generation.size==(80,64)
    assert r.canny_result(a) is result
    QTest.mouseClick(controls.canny_generate_button,Qt.LeftButton);other.radius.setValue(2)
    wait_for(lambda:other.job is not None and other.job.status=='pending')
    QTest.keyClick(other,Qt.Key_Escape)
    controls.remove_button.click();assert b.drawing_id not in window.canny_dialogs and r.canny_result(b) is None
    controls.list.setCurrentRow(1);QTest.mouseClick(controls.canny_discard_button,Qt.LeftButton)
    assert r.canny_result(a) is None and a.drawing_id not in window.canny_dialogs
    assert r.upload_count==1 and not failures
    # A large eventual grid still tunes with bounded crop resources. Opening a
    # different document while tuning restores the center panel and retires work.
    QTest.mouseClick(controls.canny_generate_button,Qt.LeftButton)
    dialog=window.canny_dialogs[a.drawing_id]
    dialog.width_input.setValue(8192);dialog.height_input.setValue(6144);dialog.preview_limit.setValue(64);ready()
    assert max(dialog.raw_result.settings.size)<=124 and r.canny_result(a) is None
    assert 'tuning:'+a.drawing_id in r.neighborhood.entries
    window.load_path(str(Path(__file__).with_name('fixtures')/'canny'/'detector-default-input.png'))
    assert window.controls_panel.isVisible() and window.preview.generation_scene is None
    assert 'tuning:'+a.drawing_id not in r.neighborhood.entries
    a=add_canny()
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
