"""Exercise the actual Qt GL context, preview, control, PNG export and resize."""
from pathlib import Path
from PIL import Image
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from tse_gpu.app import Window, configure_opengl


configure_opengl()
app = QApplication([])
window = Window()
window.show()
errors = []


def check():
    try:
        assert window.preview.renderer is not None, window.statusBar().currentMessage()
        output = Path('.test-output')
        output.mkdir(exist_ok=True)
        source = Image.new('RGBA', (4,2))
        source.putdata([(255,0,0,255), (0,255,0,255), (0,0,255,255), (255,255,255,255)]*2)
        source.save(output / 'source.png')
        window.load_path(str(output / 'source.png'))
        window.offset.setValue(.25)
        app.processEvents()
        result = window.preview.export_image((4,2), 1)
        assert result.getpixel((0,0)) == (0,255,0,255)
        result = window.preview.export_image((9,5), 4)
        result.save(output / 'rendered.png')
        assert Image.open(output / 'rendered.png').size == (9,5)
        window.resize(900, 600)
        app.processEvents()
        window.preview.grabFramebuffer()  # Test-only preview readback.
        window.grab().save(str(output / 'ui.png'))
        assert window.preview.renderer.upload_count == 1
        assert window.preview.renderer.readback_count == 2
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
