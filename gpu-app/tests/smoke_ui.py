"""Exercise the actual Qt GL context, preview, control, PNG export and resize."""
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from tse_gpu.app import Window, configure_opengl
from tse_gpu.transforms import TRANSFORM_TYPES, PARAMETERS, Wrap, Crop, RuleOfThirds, CannyEdge
from tse_gpu.output_settings import OUTPUT_PRESETS


configure_opengl()
app = QApplication([])
app.setStyle('Fusion')
window = Window()
window.show()
errors = []


def check_square_preview():
    capture = window.preview.grabFramebuffer()  # Test-only readback.
    width, height = capture.width(), capture.height()
    side = min(width, height)
    left, bottom = (width - side) // 2, (height - side) // 2
    top = height - bottom - side
    uniforms = window.preview.renderer._uniforms
    assert uniforms['output_size'] == (float(side), float(side)), (uniforms, (width,height),
        (window.preview.width(),window.preview.height(),window.preview.devicePixelRatioF()))
    assert uniforms['viewport_origin'] == (float(left), float(bottom))
    # Generated source has blue=0 everywhere. Check all four square edges are
    # painted, and any surrounding margin has the blue=33 clear color.
    for x, y in ((left, top + side // 2), (left + side - 1, top + side // 2),
                 (left + side // 2, top), (left + side // 2, top + side - 1)):
        assert capture.pixelColor(x, y).blue() == 0
    if left:
        assert abs(capture.pixelColor(0, height // 2).blue() - 33) <= 1
    if top:
        assert abs(capture.pixelColor(width // 2, 0).blue() - 33) <= 1


def check():
    try:
        assert window.preview.renderer is not None, window.statusBar().currentMessage()
        output = Path('.test-output')
        output.mkdir(exist_ok=True)
        source = Image.new('RGBA', (8,4))
        source.putdata([(x * 30, y * 60, 0, 255) for y in range(4) for x in range(8)])
        source.save(output / 'source.png')
        window.load_path(str(output / 'source.png'))
        window.show_guides.setChecked(False)  # Pixel assertions inspect the image alone.
        controls = window.transform_stack
        assert controls.list.count() == 1
        assert not controls.up_button.isEnabled() and not controls.down_button.isEnabled()
        controls.offset.setValue(.25)
        app.processEvents()
        check_square_preview()
        # Swapping editors changes presentation only, with no document edits,
        # shader rebuilds or uniform writes. Both editors share one value.
        renderer = window.preview.renderer
        writes, builds = renderer.uniform_writes, renderer.program_build_count
        events = []
        controls.changed.connect(events.append)
        controls.offset.mode_button.click()
        app.processEvents()
        assert controls.offset.spinner.isHidden() and not controls.offset.slider_page.isHidden()
        assert controls.offset.slider.value() == 250
        assert not events
        assert renderer.uniform_writes == writes and renderer.program_build_count == builds
        controls.changed.disconnect(events.append)
        controls.offset.slider.setValue(375)
        assert controls.offset.value() == .375 and controls.nodes == (Wrap(.375),)
        controls.offset.mode_button.click()
        assert not controls.offset.spinner.isHidden() and controls.offset.slider_page.isHidden()
        controls.offset.spinner.setValue(.25)
        assert controls.offset.slider.value() == 250
        result = window.preview.export_image((8,4), 1)
        assert result.getpixel((0,0)) == (60,0,0,255)

        controls.type_picker.setCurrentIndex(controls.type_picker.findText(Crop.title))
        controls.add_button.click()
        for name, value in dict(left=.25, top=0, right=.75, bottom=1).items():
            field = controls.crop_fields[name]
            field.mode_button.click()
            field.slider.setValue(round(value * 1000))
            assert field.spinner.value() == value
        assert controls.nodes == (Wrap(.25), Crop(.25,0,.75,1))
        assert controls.up_button.isEnabled() and not controls.down_button.isEnabled()
        app.processEvents()
        assert window.preview.export_image((4,4), 1).getpixel((0,0)) == (120,0,0,255)
        controls.up_button.click()
        assert controls.list.currentRow() == 0
        assert controls.nodes == (Crop(.25,0,.75,1), Wrap(.25))
        app.processEvents()
        assert window.preview.export_image((4,4), 1).getpixel((0,0)) == (90,0,0,255)
        controls.down_button.click()
        assert controls.list.currentRow() == 1
        assert controls.crop_fields['left'].value() == .25

        controls.list.setCurrentRow(0)
        assert controls.offset.value() == .25
        controls.type_picker.setCurrentIndex(controls.type_picker.findText(Wrap.title))
        controls.add_button.click()
        controls.offset.mode_button.click()
        controls.offset.slider.setValue(125)
        assert controls.nodes == (Wrap(.25), Crop(.25,0,.75,1), Wrap(.125))
        controls.up_button.click()
        assert controls.list.currentRow() == 1 and controls.offset.value() == .125
        controls.down_button.click()
        controls.list.setCurrentRow(1)
        controls.reset_button.click()
        assert controls.nodes == (Wrap(.25), Crop(), Wrap(.125))
        # Bounds cannot cross, even when a spinbox receives an invalid value.
        controls.crop_fields['left'].slider.setValue(1000)
        assert controls.nodes[1].left < controls.nodes[1].right
        assert controls.crop_fields['left'].slider.maximum() == 899
        controls.reset_button.click()
        controls.remove_button.click()
        assert controls.nodes == (Wrap(.25), Wrap(.125))
        assert controls.offset.value() == .125
        controls.remove_button.click()
        assert controls.offset.value() == .25
        controls.remove_button.click()
        assert controls.nodes == window.preview.transforms == ()
        assert controls.list.currentRow() == -1
        assert not any(button.isEnabled() for button in
                       (controls.up_button, controls.down_button, controls.remove_button, controls.reset_button))
        app.processEvents()
        assert window.preview.export_image(source.size, 1).tobytes() == source.tobytes()

        # Add after emptying the stack; switching selection must preserve values.
        controls.type_picker.setCurrentIndex(controls.type_picker.findText(Crop.title))
        controls.add_button.click()
        controls.crop_fields['left'].setValue(.3)
        controls.add_button.click()
        assert controls.crop_fields['left'].value() == .1
        controls.list.setCurrentRow(0)
        assert controls.crop_fields['left'].value() == .3
        assert controls.crop_fields['left'].slider.value() == 300
        controls.reset_button.click()
        assert controls.nodes == (Crop(), Crop())
        controls.list.setCurrentRow(1)
        controls.remove_button.click()
        controls.type_picker.setCurrentIndex(controls.type_picker.findText(Wrap.title))
        controls.add_button.click()
        controls.offset.setValue(.2)
        app.processEvents()
        result = window.preview.export_image((9,5), 4)
        result.save(output / 'rendered.png')
        assert Image.open(output / 'rendered.png').size == (9,5)
        window.resize(900, 600)
        app.processEvents()
        check_square_preview()
        window.grab().save(str(output / 'ui.png'))
        window.resize(760, 900)
        app.processEvents()
        check_square_preview()
        assert window.preview.renderer.upload_count == 1
        assert window.preview.renderer.readback_count == 5
        assert window.preview.renderer.ctx.error == 'GL_NO_ERROR'

        # OutputTransform's physical/pixel presets and DPI live in the output
        # panel rather than becoming an inert shader node.
        window.output_preset.setCurrentIndex(1)
        window.dpi.setValue(150)
        assert (window.width_input.value(),window.height_input.value()) == OUTPUT_PRESETS[0].pixels(150)
        assert not window.width_input.isEnabled() and not window.height_input.isEnabled()
        window.output_preset.setCurrentIndex(7)
        assert (window.width_input.value(),window.height_input.value()) == (1920,1080)
        window.original_size_button.click()
        assert window.output_preset.currentIndex() == 0
        assert (window.width_input.value(),window.height_input.value()) == source.size
        window.width_input.setValue(9)
        window.height_input.setValue(5)
        window.samples.setValue(2)
        with patch('tse_gpu.app.QFileDialog.getSaveFileName', return_value=(str(output/'saved-ui.png'),'')):
            window.save_image()
        with Image.open(output/'saved-ui.png') as saved:
            assert saved.size == (9,5)
            assert abs(saved.info['dpi'][0]-150) < .1
        window.original_size_button.click()
        window.last_size_button.click()
        assert (window.width_input.value(),window.height_input.value()) == (9,5)

        # Exercise every actual editor, then reset and reorder the new types.
        # Grabbed framebuffers are explicit test-only readbacks.
        while controls.nodes:
            controls.list.setCurrentRow(0)
            controls.remove_button.click()
        for kind in TRANSFORM_TYPES:
            controls.type_picker.setCurrentIndex(controls.type_picker.findText(kind.title))
            controls.add_button.click()
            app.processEvents()
            builds = renderer.program_build_count
            for name,spec in PARAMETERS[kind].items():
                field = controls.fields[kind][name]
                if spec.kind == 'number':
                    previous = field.value()
                    field.mode_button.click()
                    assert field.value() == previous
                    proposed = previous+.01 if previous+.01 <= spec.maximum else previous-.01
                    field.setValue(proposed)
                    assert getattr(controls.nodes[-1],name) == field.value()
                elif spec.kind == 'bool':
                    field.setChecked(not field.isChecked())
                    assert getattr(controls.nodes[-1],name) == field.isChecked()
                elif spec.kind == 'choice':
                    field.setCurrentIndex(2)
                    assert getattr(controls.nodes[-1],name) == 2
                else:
                    field.setValue((.2,.4,.6,.5))
                    assert getattr(controls.nodes[-1],name) == (.2,.4,.6,.5)
                assert not controls.validation_message.text(), controls.validation_message.text()
            app.processEvents()
            window.preview.grabFramebuffer()
            assert renderer.program_build_count == builds
            assert renderer.ctx.error == 'GL_NO_ERROR'
            before_reset=controls.nodes[-1]
            controls.reset_button.click()
            if kind is CannyEdge:
                assert controls.nodes[-1].drawing_id==before_reset.drawing_id
                assert controls.nodes[-1].generation==before_reset.generation
                assert all(getattr(controls.nodes[-1],name)==getattr(CannyEdge(),name) for name in PARAMETERS[CannyEdge])
            else:assert controls.nodes[-1] == kind()
            controls.remove_button.click()
        # Invalid RuleOfThirds geometry restores the old control state and tells
        # the user which constraint failed, without replacing the working node.
        controls.type_picker.setCurrentIndex(controls.type_picker.findText(RuleOfThirds.title))
        controls.add_button.click()
        controls.fields[RuleOfThirds]['px'].setValue(1)
        assert controls.nodes == (RuleOfThirds(),)
        assert controls.fields[RuleOfThirds]['px'].value() == .3
        assert controls.validation_message.text()
        controls.fields[RuleOfThirds]['gradient'].setValue(.6)
        assert not controls.validation_message.text()
        app.processEvents()
        window.grab().save(str(output/'ui-rule-of-thirds.png'))
        assert renderer.upload_count == 1
        assert renderer.readback_count == 6
        assert renderer.ctx.error == 'GL_NO_ERROR'

        names = [controls.type_picker.itemText(i) for i in range(controls.type_picker.count())]
        assert names == sorted(names,key=str.casefold)
        assert set(names) == {kind.title for kind in TRANSFORM_TYPES}
        while controls.nodes:
            controls.list.setCurrentRow(0)
            controls.remove_button.click()
        controls.type_picker.setCurrentIndex(controls.type_picker.findText(Wrap.title))
        controls.add_button.click()
        controls.offset.setValue(.25)
        controls.type_picker.setCurrentIndex(controls.type_picker.findText(Crop.title))
        controls.add_button.click()
        controls.crop_fields['left'].setValue(.25)
        window.preview_tabs.setCurrentIndex(0)
        window.show_guides.setChecked(True)
        app.processEvents()
        assert window.preview.overlay.items

        def check_gl(label):
            # OpenGL error queries require the widget's context to be current;
            # export deliberately releases it before PNG encoding returns.
            window.preview.makeCurrent()
            try:
                error = renderer.ctx.error
                assert error == 'GL_NO_ERROR', (label,error)
            finally:
                window.preview.doneCurrent()

        def click_use(row):
            item = controls.list.item(row)
            before = item.checkState()
            rect = controls.list.visualItemRect(item)
            QTest.mouseClick(controls.list.viewport(),Qt.LeftButton,
                             pos=QPoint(rect.left()+8,rect.center().y()))
            app.processEvents()
            assert item.checkState() != before
            check_gl(('toggle',row))

        click_use(1)
        assert controls.nodes[1] == Crop(left=.25,enabled=False)
        assert '(off)' in controls.list.item(1).text()
        assert not window.preview.overlay.items
        assert '(off)' in window.comparison_label.text()
        controls.crop_fields['left'].setValue(.3)
        assert not controls.nodes[1].enabled
        # Disabled Crop contributes no sampling; the remaining Wrap still runs.
        assert window.preview.export_image(source.size,1).getpixel((0,0)) == (60,0,0,255)
        controls.up_button.click()
        assert controls.nodes == (Crop(left=.3,enabled=False),Wrap(.25))
        assert controls.list.item(0).checkState() == Qt.Unchecked
        controls.reset_button.click()
        assert controls.nodes[0] == Crop(enabled=False)
        controls.crop_fields['left'].setValue(.2)
        click_use(0)
        assert controls.nodes[0] == Crop(left=.2)
        assert window.preview.overlay.items
        click_use(0)
        click_use(1)
        assert all(not node.enabled for node in controls.nodes)
        assert not window.preview.overlay.items
        window.original_size_button.click()
        window.samples.setValue(1)
        with patch('tse_gpu.app.QFileDialog.getSaveFileName', return_value=(str(output/'bypassed.png'),'')):
            window.save_image()
        with Image.open(output/'bypassed.png') as saved:
            assert saved.tobytes() == source.tobytes()
        assert renderer.upload_count == 1
        assert renderer.readback_count == 8
        check_gl('saved disabled stack')
        window.grab().save(str(output/'ui-use-transform.png'))
        print('Qt UI smoke passed:', window.preview.renderer.device)
    except BaseException as exc:
        errors.append(exc)
    finally:
        window.close()
        app.quit()


QTimer.singleShot(1000, check)
app.exec()
if errors:
    raise errors[0]
