"""Step 1 in the real Qt-owned GL context, including async paint and cleanup."""
from pathlib import Path
import time
from PIL import Image
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from tse_gpu.app import Window, configure_opengl
from tse_gpu.neighborhood import NeighborhoodSettings
from tse_gpu.transforms import Wrap, Crop


configure_opengl()
app = QApplication([])
window = Window(settings_dir=Path('.test-output')/'settings'/'smoke_neighborhood')
window.show()
failures = []
window.preview.failed.connect(failures.append)
window.preview.neighborhood_failed.connect(failures.append)


def wait_for(predicate):
    deadline = time.monotonic()+15
    while not predicate():
        assert not failures, failures
        assert time.monotonic() < deadline, 'Qt compute job timed out'
        app.processEvents()
        QTest.qWait(2)


try:
    wait_for(lambda: window.preview.renderer is not None)
    preview, renderer = window.preview, window.preview.renderer
    folder = Path('.test-output')
    folder.mkdir(exist_ok=True)
    path = folder/'neighborhood-source.png'
    Image.new('RGBA',(31,17),(40,120,200,127)).save(path)
    window.load_path(str(path))
    prefix = (Wrap(.1),Crop(.1,.2,.8,.9))
    settings = NeighborhoodSettings((523,311),samples=2)
    job = preview.request_neighborhood('canny-a',prefix,settings)
    wait_for(lambda: job.status == 'ready')
    stages, result = renderer.neighborhood, job.result
    assert renderer.ctx.version_code >= 430
    assert renderer.upload_count == 1 and renderer.readback_count == 0
    assert stages.counters.input_runs == stages.counters.luminance_runs == stages.counters.convolution_runs == 1
    # Actual resize/tab/export-settings events must not redetect an unchanged prefix.
    for size in ((1400,700),(800,1000)):
        window.resize(*size)
        app.processEvents()
        assert preview.request_neighborhood('canny-a',prefix,settings) is job
    preview.makeCurrent()
    try:
        actual = result.texture('input').read()  # Test-only GPU inspection.
        expected = renderer.export_rgba(settings.size,prefix,2)
        renderer.ctx.detect_framebuffer(preview.defaultFramebufferObject()).use()
        assert actual == expected
        assert renderer.ctx.error == 'GL_NO_ERROR'
    finally:
        preview.doneCurrent()
    # Cancel with GPU tiles in flight. The accepted result remains available.
    pending = preview.request_neighborhood('canny-a',(Wrap(.2),),NeighborhoodSettings((1024,1024)))
    wait_for(lambda: stages.counters.dispatches > 18)
    preview.cancel_neighborhood(pending)
    wait_for(lambda: not stages.busy)
    assert pending.status == 'cancelled' and result.valid
    pending = preview.request_neighborhood('canny-a',(Wrap(.3),),NeighborhoodSettings((1024,1024)))
    window.close()  # cleanup owns the current Qt context, including cancelled work
    assert pending.status == 'cancelled'
    assert stages.counters.allocated_bytes == 0
    assert not result.valid and not failures
    print('Qt neighborhood smoke passed:', renderer.device)
finally:
    window.close()
