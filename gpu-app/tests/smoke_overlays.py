"""Actual Qt mouse gestures, comparison rendering and overlay/export separation."""
from pathlib import Path
import math

from PIL import Image
from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from tse_gpu.app import Window, configure_opengl
from tse_gpu.transforms import (TRANSFORM_TYPES, Wrap, Crop, Border, CircleMask,
    Rotate, Polar, SquarePolar, SoftSquarePolar, LayerCake, QuadSpace,
    VariableStretch3, RuleOfThirds)


configure_opengl()
app = QApplication([])
app.setStyle('Fusion')
window = Window(settings_dir=Path('.test-output')/'settings'/'smoke_overlays')
window.show()
errors = []
output = Path('.test-output')
side = 'after'


def canvas():
    return window.preview.before_overlay if side == 'before' else window.preview.overlay


def select_side(value):
    global side
    side = value


def settle():
    app.processEvents()
    window.preview.repaint()
    app.processEvents()


def add(kind):
    picker = window.transform_stack.type_picker
    picker.setCurrentIndex(picker.findText(kind.title))
    window.transform_stack.add_button.click()
    settle()


def select_only(kind, tab):
    controls = window.transform_stack
    while controls.nodes:
        controls.list.setCurrentRow(0)
        controls.remove_button.click()
    add(kind)
    select_side(tab)
    settle()


def position(uv):
    return canvas().to_widget(uv).toPoint()


def drag(start, end, key):
    target = canvas()
    start_pixel,end_pixel = position(start),position(end)
    hit = target.hit_test(start_pixel)
    assert hit is not None and hit.key == key, (key,hit,start_pixel,target.image_rect)
    QTest.mousePress(target,Qt.LeftButton,pos=start_pixel)
    QTest.mouseMove(target,end_pixel,delay=10)
    QTest.mouseRelease(target,Qt.LeftButton,pos=end_pixel)
    settle()


def near(value,expected,tolerance=.006):
    # Integer mouse positions and fractional DPI introduce up to a pixel of
    # unit-coordinate error (amplified by radius-to-blend/angle conversion).
    assert abs(value-expected) <= tolerance, (value,expected)


def check():
    try:
        assert window.preview.renderer,window.statusBar().currentMessage()
        output.mkdir(exist_ok=True)
        source = Image.new('RGBA',(8,4))
        source.putdata([(x*30,y*60,0,255) for y in range(4) for x in range(8)])
        source.save(output/'overlay-source.png')
        window.load_path(str(output/'overlay-source.png'))
        controls = window.transform_stack
        add(Wrap)
        controls.offset.setValue(.25)
        add(Crop)
        add(LayerCake)
        controls.list.setCurrentRow(1)
        select_side('before')
        settle()
        renderer = window.preview.renderer
        source_texture = renderer.texture
        # Both input and output of the selected Crop appear simultaneously.
        assert window.preview.before_transforms == (Wrap(.25),)
        assert window.preview.display_transforms == controls.nodes[:2]
        window.show_guides.setChecked(False)
        settle()
        capture = window.preview.grabFramebuffer()  # Test-only readback.
        x = round(capture.width()/window.preview.width()*position((.0625,.125)).x())
        y = round(capture.height()/window.preview.height()*position((.0625,.125)).y())
        assert abs(capture.pixelColor(x,y).red()-60) <= 2
        window.show_guides.setChecked(True)
        settle()
        builds = renderer.program_build_count
        for _ in range(3):
            settle()
        assert renderer.program_build_count == builds
        original_crop = controls.nodes[1]
        QTest.mouseClick(canvas(),Qt.LeftButton,pos=position((.104,.7)))
        assert controls.nodes[1] == original_crop
        drag((.1,.7),(.25,.7),'left')
        near(controls.nodes[1].left,.25)
        near(controls.crop_fields['left'].value(),.25)
        assert renderer.program_build_count == builds
        # Atomic corner dragging and rectangle translation, after resize/DPR.
        controls.reset_button.click()
        window.resize(900,650)
        settle()
        drag((.1,.1),(.2,.3),'left,top')
        near(controls.nodes[1].left,.2)
        near(controls.nodes[1].top,.3)
        drag((.55,.6),(.6,.65),'move')
        near(controls.nodes[1].left,.25)
        near(controls.nodes[1].top,.35)
        window.grab().save(str(output/'overlay-crop-before.png'))
        # Export always uses the complete stack, unaffected by tabs or guides.
        final = window.preview.export_image((8,8),1).tobytes()
        select_side('after')
        window.show_guides.setChecked(False)
        settle()
        assert window.preview.export_image((8,8),1).tobytes() == final
        window.show_guides.setChecked(True)

        select_only(Border,'after')
        controls.fields[Border]['left'].setValue(.1)
        settle()
        drag((.1,.65),(.2,.65),'left')
        near(controls.nodes[0].left,.2)

        select_only(CircleMask,'after')
        drag((.65,.5),(.8,.5),'diameter')
        near(controls.nodes[0].diameter,.6)
        inner = controls.nodes[0].diameter/2*controls.nodes[0].blend
        drag((.5,.5-inner),(.5,.35),'blend')
        near(controls.nodes[0].blend,.5)
        window.grab().save(str(output/'overlay-mask-after.png'))

        select_only(Rotate,'after')
        angle = .3*math.tau
        drag((.5+.4*math.cos(angle),.5+.4*math.sin(angle)),(.9,.5),'rotation')
        near(min(controls.nodes[0].turns,1-controls.nodes[0].turns),0)
        controls.fields[Rotate]['preset'].setCurrentIndex(2)
        assert not any(item.draggable for item in canvas().items)

        select_only(Wrap,'before')
        drag((0,.6),(.4,.6),'rotation')
        near(controls.nodes[0].offset,.4)
        select_side('after')
        settle()
        drag((.6,.6),(.7,.6),'rotation')
        near(controls.nodes[0].offset,.3)

        select_only(Polar,'after')
        drag((.5,1),(.95,.5),'rotation')
        near(controls.nodes[0].rotate,.75)
        select_side('before')
        settle()
        drag((.75,.6),(.2,.6),'rotation')
        near(controls.nodes[0].rotate,.2)

        select_only(SquarePolar,'before')
        drag((.5,.6),(.25,.6),'rotation')
        near(controls.nodes[0].rotate,90,.6)
        select_only(SoftSquarePolar,'before')
        drag((.375,.6),(.5,.6),'rotation')
        near(controls.nodes[0].rotate,.625)
        select_side('after')
        assert not canvas().items

        select_only(LayerCake,'after')
        drag((.3,.5),(.3,.3),'cutoff')
        near(controls.nodes[0].cutoff,.7)
        select_only(QuadSpace,'before')
        drag((.125,.6),(.2,.6),'one')
        near(controls.nodes[0].one,.2)
        select_only(VariableStretch3,'after')
        drag((.5,.1),(.75,.1),'center')
        near(controls.nodes[0].center,.75)
        drag((.5,.55),(.55,.55),'width')
        near(controls.nodes[0].width,.2)
        drag((.1,.8),(.1,.7),'lowest')
        near(controls.nodes[0].lowest,.3)
        select_side('before')
        settle()
        drag((.1,.6),(.1,.58),'low')
        near(controls.nodes[0].low,.42)
        controls.fields[VariableStretch3]['cutoff'].setValue(.9)
        settle()
        cutoff = next(g for g in canvas().items if g.key == 'cutoff')
        near(cutoff.points[0][1],.1)
        drag((.1,.1),(.1,.15),'cutoff')
        near(controls.nodes[0].cutoff,.85)
        window.grab().save(str(output/'overlay-stretch-before.png'))

        select_only(RuleOfThirds,'before')
        window.resize(1000,800)
        settle()
        drag((.3,.7),(.32,.66),'p')
        near(controls.nodes[0].px,.32)
        near(controls.nodes[0].py,.34)
        near(controls.fields[RuleOfThirds]['px'].value(),.32)
        drag((.001,.2),(.001,.18),'tl')
        near(controls.nodes[0].tl,.82)
        window.grab().save(str(output/'overlay-rule-before.png'))
        target = canvas()
        original = controls.nodes[0]
        QTest.mousePress(target,Qt.LeftButton,pos=position((original.px,1-original.py)))
        QTest.mouseMove(target,position((.36,.62)),delay=10)
        assert controls.nodes[0] != original
        QTest.keyClick(target,Qt.Key_Escape)
        QTest.mouseRelease(target,Qt.LeftButton,pos=position((.36,.62)))
        assert controls.nodes[0] == original
        # Selection invalidates an in-flight drag, including repeated types.
        add(RuleOfThirds)
        controls.list.setCurrentRow(0)
        settle()
        QTest.mousePress(target,Qt.LeftButton,pos=position((original.px,1-original.py)))
        controls.list.setCurrentRow(1)
        QTest.mouseRelease(target,Qt.LeftButton,pos=position((.4,.4)))
        assert controls.nodes[1] == RuleOfThirds()
        assert renderer.texture is source_texture
        assert renderer.upload_count == 1
        assert renderer.readback_count == 2
        assert renderer.ctx.error == 'GL_NO_ERROR'
        print('Qt overlay gestures passed:',renderer.device)
    except BaseException as exc:
        errors.append(exc)
    finally:
        window.close()
        app.quit()


QTimer.singleShot(1000,check)
app.exec()
if errors:
    raise errors[0]
