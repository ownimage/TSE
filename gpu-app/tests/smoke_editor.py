"""Real Qt gestures, exact local/outer history and GPU-only editor presentation."""
from pathlib import Path
import struct,time
from PIL import Image
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from PySide6.QtCore import Qt,QPoint,QPointF
from PySide6.QtGui import QWheelEvent
from tse_gpu.app import Window,configure_opengl
from tse_gpu.transforms import CannyEdge

configure_opengl();app=QApplication([]);window=Window(settings_dir=Path('.test-output')/'settings'/'smoke_editor');window.show();failures=[]
window.preview.failed.connect(failures.append);window.preview.neighborhood_failed.connect(failures.append)

def wait_for(predicate):
    deadline=time.monotonic()+45
    while not predicate():
        assert not failures,failures
        assert time.monotonic()<deadline,'Editor command timed out'
        app.processEvents();QTest.qWait(2)

def settled():
    for _ in range(2):
        wait_for(lambda:editor.session.ready and not r.editors.busy and not editor.queue and editor.hover is None)
        editor.refresh();app.processEvents()
    assert not editor.session.error,editor.session.error

def native(x,y):
    rect=window.preview.overlay.image_rect;region=editor.region;w,h=editor.session.workspace.size
    return QPoint(round(rect.left()+(x/w-region[0])/(region[2]-region[0])*rect.width()),
                  round(rect.top()+(1-y/h-region[1])/(region[3]-region[1])*rect.height()))

def tool(name):editor.tool.setCurrentIndex(editor.tool.findData(name))

def drag(a,b,back=False):
    QTest.mousePress(editor.canvas,Qt.LeftButton,Qt.NoModifier,native(*a))
    QTest.mouseMove(editor.canvas,native(*b))
    if back:QTest.mouseMove(editor.canvas,native(*a))
    QTest.mouseRelease(editor.canvas,Qt.LeftButton,Qt.NoModifier,native(*(a if back else b)))

def read(name='map'):
    return window.preview.in_context(lambda:editor.session.workspace.texture(name).read())

try:
    wait_for(lambda:window.preview.renderer is not None)
    out=Path('.test-output');out.mkdir(exist_ok=True);source=out/'editor-source.png'
    Image.new('RGBA',(64,64),(0,0,0,255)).save(source);window.load_path(str(source))
    r=window.preview.renderer;controls=window.transform_stack
    controls.type_picker.setCurrentIndex(controls.type_picker.findData(CannyEdge));controls.add_button.click()
    controls.canny_generate_button.click();generation=next(iter(window.canny_dialogs.values()))
    generation.width_input.setValue(64);generation.height_input.setValue(64)
    wait_for(lambda:not generation.coalesce.isActive() and generation.job and generation.job.status=='ready')
    generation.refresh();generation.continue_button.click()
    wait_for(lambda:generation.job and generation.job.status=='ready')
    generation.refresh();generation.keep.click();node=controls.selected_canny();opening=r.canny_result(node)
    before=window.preview.export_image((96,96),2).tobytes();uploads=r.upload_count
    controls.canny_edit_button.click();editor=window.drawing_editor;settled()
    assert editor.isVisible() and editor.canvas.isVisible() and not controls.isEnabled()
    tool('on');drag((8.5,20.5),(52.5,20.5));drag((8.5,40.5),(52.5,40.5));settled()
    pixels=read();assert sum(struct.unpack('4096I',pixels))==90
    assert len(editor.session.history)==2
    assert window.preview.export_image((96,96),2).tobytes()==before
    tool('toggle');drag((8.5,20.5),(52.5,20.5),back=True);settled()
    assert sum(struct.unpack('4096I',read()))==45
    editor.undo_button.click();settled();assert read()==pixels
    QTest.keyClick(editor.canvas,Qt.Key_Y,Qt.ControlModifier);settled();assert read()!=pixels
    QTest.keyClick(editor.canvas,Qt.Key_Z,Qt.ControlModifier);settled();assert read()==pixels
    tool('off');QTest.mousePress(editor.canvas,Qt.LeftButton,Qt.NoModifier,native(20.5,20.5))
    QTest.mouseMove(editor.canvas,native(30.5,20.5));QTest.keyClick(editor.canvas,Qt.Key_Escape)
    QTest.mouseRelease(editor.canvas,Qt.LeftButton,Qt.NoModifier,native(30.5,20.5));settled();assert read()==pixels
    # Gap-filled line, explicit curve updates and authored vertex constraints.
    editor.auto.setChecked(False);tool('line')
    QTest.mouseClick(editor.canvas,Qt.LeftButton,Qt.NoModifier,native(8.5,52.5))
    QTest.mouseClick(editor.canvas,Qt.LeftButton,Qt.NoModifier,native(35.5,52.5));settled()
    assert editor.session.dirty and not editor.apply.isEnabled()
    editor.refit.click();settled();assert not editor.session.dirty
    editor.auto.setChecked(True)
    tool('vertex');QTest.mouseClick(editor.canvas,Qt.LeftButton,Qt.NoModifier,native(20.5,20.5));settled()
    assert struct.unpack_from('I',read('constraints'),4*(20+20*64))[0]==1
    QTest.mouseClick(editor.canvas,Qt.LeftButton,Qt.ShiftModifier,native(20.5,20.5));settled()
    if editor.session.dirty:editor.refit.click();settled()
    assert struct.unpack_from('I',read('constraints'),4*(20+20*64))[0]==2
    editor.auto.setChecked(True)
    # Every record-only tool, including explicit reset and class mapping.
    for name in ('color','reset_color','thickness','reset_thickness','remap'):
        tool(name);editor.thickness.setCurrentIndex(4);editor.color.setValue((.8,.1,.3,.7))
        drag((12.5,20.5),(28.5,20.5));settled()
    tool('delete');drag((10.5,52.5),(32.5,52.5));settled()
    tool('keep');QTest.mouseClick(editor.canvas,Qt.LeftButton,Qt.NoModifier,native(20.5,20.5));settled()
    assert sum(struct.unpack('4096I',read()))==45
    editor.undo_button.click();settled()
    # Zoom/pan are presentation changes and leave accepted output alone.
    point=QPointF(native(20.5,20.5));event=QWheelEvent(point,QPointF(editor.canvas.mapToGlobal(point.toPoint())),QPoint(),QPoint(0,240),Qt.NoButton,Qt.NoModifier,Qt.NoScrollPhase,False)
    app.sendEvent(editor.canvas,event);assert editor.zoom>1
    QTest.mousePress(editor.canvas,Qt.MiddleButton,Qt.NoModifier,QPoint(180,180));QTest.mouseMove(editor.canvas,QPoint(200,200));QTest.mouseRelease(editor.canvas,Qt.MiddleButton,Qt.NoModifier,QPoint(200,200))
    window.resize(1270,820);app.processEvents();editor.home.click();settled();assert editor.region==(0.,0.,1.,1.)
    tool('pick');QTest.mouseClick(editor.canvas,Qt.LeftButton,Qt.NoModifier,native(20.5,20.5));settled()
    assert editor.session.selected is not None,(editor.current_pick,editor.region)
    editor.copy.click();assert 'tse-canny-chain-v1' in editor.diagnostic_payload
    if app.clipboard().text()!=editor.diagnostic_payload:
        assert editor.diagnostic_dialog.isVisible();editor.diagnostic_dialog.close()
    for check in editor.checks.values():check.setChecked(True)
    window.grab().save(str(out/'editor-main.png'));editor.grab().save(str(out/'editor-tools.png'))
    editor.apply.click();wait_for(lambda:window.drawing_editor is None and not r.editors.busy)
    applied=r.canny_result(controls.selected_canny());assert hasattr(applied,'editor_version')
    after=window.preview.export_image((96,96),2).tobytes();assert after!=before
    window.restore_drawing(False);assert r.canny_result(controls.selected_canny()).revision==opening.revision
    assert window.preview.export_image((96,96),2).tobytes()==before
    window.restore_drawing(True);assert window.preview.export_image((96,96),2).tobytes()==after
    # Authored refitting must preserve the authored map instead of redetecting.
    controls.canny_review_button.click();generation=window.canny_dialogs[node.drawing_id]
    generation.preference.setValue(1.8);app.processEvents()
    assert generation.job is None and not generation.coalesce.isActive()
    generation.refit_button.click();editor=window.drawing_editor
    wait_for(lambda:editor.session.ready and editor.session.node.generation.curve_preference==1.8)
    settled();editor.cancel.click();wait_for(lambda:window.drawing_editor is None and not r.editors.busy)
    assert window.preview.export_image((96,96),2).tobytes()==after
    controls.canny_edit_button.click();editor=window.drawing_editor;settled()
    tool('off');drag((10.5,20.5),(30.5,20.5));settled();editor.cancel.click()
    wait_for(lambda:window.drawing_editor is None and not r.editors.busy)
    assert window.preview.export_image((96,96),2).tobytes()==after and r.upload_count==uploads
    assert window.preview.in_context(lambda:r.ctx.error)=='GL_NO_ERROR'
    print('Qt pixel/chain editor, sparse/exact history, tools, zoom/pan, Apply/Cancel and outer history passed.')
finally:window.close();app.processEvents()
