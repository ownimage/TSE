"""Visible node-owned style controls and per-chain sparse updates in real Qt."""
from pathlib import Path
import time
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication,QScrollArea
from tse_gpu.app import Window,configure_opengl
from tse_gpu.transforms import CannyEdge,Rotate,Polar

configure_opengl();app=QApplication([]);window=Window(settings_dir=Path('.test-output')/'settings'/'smoke_styled_canny');window.show()
failures=[];window.preview.failed.connect(failures.append);window.preview.neighborhood_failed.connect(failures.append)
def wait_for(predicate):
    deadline=time.monotonic()+45
    while not predicate():
        assert not failures,failures
        assert time.monotonic()<deadline,'Styled Canny UI timed out'
        app.processEvents();QTest.qWait(2)
def show_field(field):
    scroll=window.findChild(QScrollArea);scroll.ensureWidgetVisible(field);app.processEvents()

def select_tab(title):
    tabs=window.transform_stack.canny_tabs
    tabs.setCurrentIndex(next(i for i in range(tabs.count()) if tabs.tabText(i)==title))

try:
    wait_for(lambda:window.preview.renderer is not None)
    window.load_path(str(Path(__file__).with_name('fixtures')/'canny/detector-default-input.png'))
    controls=window.transform_stack;r=window.preview.renderer
    controls.type_picker.setCurrentIndex(controls.type_picker.findText(CannyEdge.title));controls.add_button.click();app.processEvents()
    show_field(controls.canny_generate_button);QTest.mouseClick(controls.canny_generate_button,Qt.LeftButton)
    node=controls.selected_canny();dialog=window.canny_dialogs[node.drawing_id]
    dialog.width_input.setValue(160);dialog.height_input.setValue(128)
    wait_for(lambda:not dialog.coalesce.isActive() and dialog.job and dialog.job.status=='ready')
    dialog.refresh();dialog.continue_button.click()
    wait_for(lambda:dialog.job and dialog.job.status=='ready')
    dialog.refresh();dialog.keep.click();app.processEvents()
    result=r.canny_result(node);assert result and not dialog.isVisible()
    initial=window.preview.export_image((640,512),2).tobytes()
    geometry=result.buffer('fit_segments');index=result.buffer('geometry_data')
    dispatches=r.pixel_graphs.counters.dispatches;builds=r.program_build_count
    fields=controls.fields[CannyEdge]
    select_tab('Lines');show_field(fields['show_lines'])
    QTest.mouseClick(fields['show_lines'],Qt.LeftButton)
    without=window.preview.export_image((640,512),2).tobytes();assert without!=initial
    QTest.mouseClick(fields['show_lines'],Qt.LeftButton)
    fields['medium_width'].setValue(2.1);fields['thick_width'].setValue(3.)
    fields['line_color'].setValue((.08,.28,.72,.8));fields['line_opacity'].setValue(.85)
    for tab in range(controls.canny_tabs.count()):
        controls.canny_tabs.setCurrentIndex(tab);app.processEvents()
    controls.chain_id.setValue(0);assert controls.chain_key is not None
    controls.chain_class.setCurrentIndex(4);controls.chain_use_color.setChecked(True)
    controls.chain_color.setValue((.9,.15,.05,1.));app.processEvents()
    node=controls.selected_canny();assert len(node.chain_styles)==1
    colored=window.preview.export_image((640,512),2).tobytes();assert colored!=initial
    select_tab('Shadow')
    fields['show_shadow'].setChecked(True);fields['shadow_color'].setValue((.5,.5,.5,.6));fields['shadow_width'].setValue(2.)
    select_tab('Ends');fields['end_shape'].setCurrentIndex(1);fields['end_length_type'].setCurrentIndex(0)
    select_tab('Lines');fields['equalize'].setCurrentIndex(2)
    select_tab('Pixels');fields['white_fade'].setValue(.1)
    # Every style change reuses accepted geometry/index and the composed program.
    window.preview.repaint();app.processEvents()
    assert r.canny_result(node).buffer('fit_segments') is geometry and r.canny_result(node).buffer('geometry_data') is index
    assert r.pixel_graphs.counters.dispatches==dispatches and r.program_build_count==builds
    assert r.upload_count==1
    select_tab('Lines');show_field(fields['show_lines'])
    out=Path('.test-output');out.mkdir(exist_ok=True)
    window.grab().save(str(out/'styled-canny-main.png'))
    window.preview.export_image((1280,960),2).save(out/'styled-canny-export.png')
    # Guides are absent from export regardless of the current review tab.
    normal=window.preview.export_image((160,128),2).tobytes()
    controls.canny_review_button.click();app.processEvents()
    assert window.preview.export_image((160,128),2).tobytes()==normal
    controls.reset_button.click();assert not controls.selected_canny().chain_styles
    assert r.canny_result(node).buffer('fit_segments') is geometry
    window.preview.makeCurrent()
    try:assert r.ctx.error=='GL_NO_ERROR'
    finally:window.preview.doneCurrent()
    window.close();assert r.neighborhood.counters.allocated_bytes==0 and not failures
    print('Qt styled Canny smoke passed:',r.device)
finally:window.close()
