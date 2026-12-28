"""Real Qt Save/Load/Duplicate integration and fresh-window authored reopening."""
from pathlib import Path
from unittest.mock import patch
import time
from PIL import Image
from PySide6.QtWidgets import QApplication,QFileDialog
from PySide6.QtTest import QTest
from PySide6.QtCore import Qt,QPoint
from tse_gpu.app import Window,configure_opengl
from tse_gpu.transforms import CannyEdge,Wrap

configure_opengl();app=QApplication([]);window=Window(settings_dir=Path('.test-output')/'settings'/'smoke_drawing_files');window.show();failures=[]
window.preview.failed.connect(failures.append);window.preview.neighborhood_failed.connect(failures.append)

def wait(predicate):
    deadline=time.monotonic()+45
    while not predicate():
        assert not failures,failures
        assert time.monotonic()<deadline,'Drawing file UI timed out'
        app.processEvents();QTest.qWait(2)

def settle(editor):
    wait(lambda:editor.session.ready and not window.preview.renderer.editors.busy and not editor.queue and editor.hover is None)
    editor.refresh();app.processEvents();assert not editor.session.error,editor.session.error

def native(editor,x,y):
    rect=window.preview.overlay.image_rect;w,h=editor.session.workspace.size
    return QPoint(round(rect.left()+x/w*rect.width()),round(rect.top()+(1-y/h)*rect.height()))

def export(node):return window.preview.in_context(lambda:window.preview.renderer.export_rgba((97,73),(window.transform_stack.nodes[0],node),3))

try:
    out=Path('.test-output');out.mkdir(exist_ok=True)
    source=out/'drawing-files-source.png';file=out/'drawing-files.tsecanny'
    Image.new('RGBA',(48,32),(0,0,0,255)).save(source)
    wait(lambda:window.preview.renderer is not None)
    window.load_path(str(source));controls=window.transform_stack
    controls.type_picker.setCurrentIndex(controls.type_picker.findData(Wrap));controls.add_button.click()
    controls.type_picker.setCurrentIndex(controls.type_picker.findData(CannyEdge));controls.add_button.click()
    controls.canny_generate_button.click();generation=next(iter(window.canny_dialogs.values()))
    generation.width_input.setValue(48);generation.height_input.setValue(32)
    wait(lambda:not generation.coalesce.isActive() and generation.job and generation.job.status=='ready')
    generation.refresh();generation.continue_button.click()
    wait(lambda:generation.job and generation.job.status=='ready')
    generation.refresh();generation.keep.click()
    controls.canny_edit_button.click();editor=window.drawing_editor;settle(editor)
    editor.tool.setCurrentIndex(editor.tool.findData('on'))
    QTest.mousePress(editor.canvas,Qt.LeftButton,Qt.NoModifier,native(editor,6.5,10.5))
    QTest.mouseMove(editor.canvas,native(editor,38.5,10.5))
    QTest.mouseRelease(editor.canvas,Qt.LeftButton,Qt.NoModifier,native(editor,38.5,10.5));settle(editor)
    editor.tool.setCurrentIndex(editor.tool.findData('vertex'))
    QTest.mouseClick(editor.canvas,Qt.LeftButton,Qt.NoModifier,native(editor,20.5,10.5));settle(editor)
    editor.apply.click();wait(lambda:window.drawing_editor is None)
    node=controls.selected_canny();r=window.preview.renderer;expected=export(node);uploads=r.upload_count
    with patch.object(QFileDialog,'getSaveFileName',return_value=(str(file),'')):
        controls.canny_save_button.click()
    assert file.exists() and r.drawing_io['saves']==1
    assert r.upload_count==uploads
    window.close();app.processEvents()

    window=Window(settings_dir=Path('.test-output')/'settings'/'smoke_drawing_files');window.preview.failed.connect(failures.append);window.preview.neighborhood_failed.connect(failures.append);window.show()
    wait(lambda:window.preview.renderer is not None)
    window.load_path(str(source));controls=window.transform_stack;r=window.preview.renderer
    controls.type_picker.setCurrentIndex(controls.type_picker.findData(Wrap));controls.add_button.click()
    controls.type_picker.setCurrentIndex(controls.type_picker.findData(CannyEdge));controls.add_button.click()
    node=controls.selected_canny();uid=node.drawing_id
    with patch.object(QFileDialog,'getOpenFileName',return_value=(str(file),'')):
        controls.canny_load_button.click()
    node=controls.selected_canny();assert node.drawing_id==uid
    assert export(node)==expected
    assert not r.canny_stale(node,window.canny_prefix(uid))
    assert r.neighborhood.counters.input_runs==0 and r.pixel_graphs.counters.line_builds==0
    assert window.undo_drawing_action.isEnabled()
    window.undo_drawing_action.trigger();assert r.canny_result(controls.selected_canny()) is None
    window.redo_drawing_action.trigger();node=controls.selected_canny();assert export(node)==expected
    # Diagnostic controls expose only retained structural stages after reopening.
    controls.canny_review_button.click();dialog=window.canny_dialogs[uid];dialog.view()
    assert all(not dialog.stage.model().item(i).isEnabled() for i in range(8,dialog.stage.count()))
    controls.canny_edit_button.click();editor=window.drawing_editor;settle(editor)
    assert window.preview.in_context(lambda:editor.session.workspace.texture('constraints').read()).count(b'\x01')>=1
    editor.reject();wait(lambda:window.drawing_editor is None)
    # Duplicate shares immutable geometry but isolates settings, Use and edits.
    controls.duplicate_button.click();copy=controls.selected_canny()
    assert copy.drawing_id!=uid and r.canny_result(copy).content_id==r.canny_result(node).content_id
    original=export(node);controls.fields[CannyEdge]['line_color'].setValue((1.,0.,0.,1.))
    copy=controls.selected_canny();assert copy.line_color!=node.line_color and export(node)==original
    controls.reset_button.click();copy=controls.selected_canny()
    assert r.canny_result(copy) is not None and copy.generation==node.generation
    controls.list.item(controls.list.currentRow()).setCheckState(Qt.Unchecked)
    assert not controls.selected_canny().enabled and r.canny_result(copy) is not None
    controls.remove_button.click();assert copy.drawing_id not in r._canny_drawings
    controls.list.setCurrentRow(next(i for i,n in enumerate(controls.nodes) if isinstance(n,CannyEdge)))
    node=controls.selected_canny();assert export(node)==expected
    # Failed load keeps the current drawing and its history intact.
    invalid=out/'invalid-drawing.tsecanny';invalid.write_bytes(b'invalid')
    accepted=r.canny_result(node);history=len(window.drawing_history)
    try:window.load_drawing_path(invalid,node.drawing_id)
    except ValueError:pass
    else:raise AssertionError('Invalid drawing unexpectedly loaded')
    assert r.canny_result(node) is accepted and len(window.drawing_history)==history
    window.preview.in_context(lambda:None)
    assert window.preview.in_context(lambda:r.ctx.error)=='GL_NO_ERROR'
    print('Drawing file smoke passed:',r.device,'save/reopen, authored constraints, undo/redo, duplication and cleanup')
finally:
    window.close();app.processEvents()
    if window.preview.renderer and window.preview.renderer._neighborhood:
        assert window.preview.renderer.neighborhood.counters.allocated_bytes==0
