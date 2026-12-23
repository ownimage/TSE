"""Exercise the actual Qt GL context, preview, control, PNG export and resize."""
from pathlib import Path
from PIL import Image
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from tse_gpu.app import Window, configure_opengl
from tse_gpu.transforms import Wrap, Crop


configure_opengl()
app = QApplication([])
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
    assert uniforms['output_size'] == (float(side), float(side))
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

        controls.type_picker.setCurrentIndex(1)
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
        controls.type_picker.setCurrentIndex(0)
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
        controls.type_picker.setCurrentIndex(1)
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
        controls.type_picker.setCurrentIndex(0)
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
