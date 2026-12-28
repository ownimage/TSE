"""Real Qt menus, dual preview, properties, recent images and stack persistence."""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import time
import shutil

from PIL import Image
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from tse_gpu.app import Window, configure_opengl
from tse_gpu.preferences import Properties, PropertiesDialog
from tse_gpu.transform_file import read_stack, save_stack
from tse_gpu.transforms import CannyEdge, Crop, Wrap

configure_opengl()
app = QApplication([])
out = Path('.test-output')
out.mkdir(exist_ok=True)
temporary = TemporaryDirectory(dir=out)
directory = Path(temporary.name).resolve()
settings = directory / 'settings'
window = Window(settings_dir=settings)
failures = []
window.preview.failed.connect(failures.append)
window.preview.neighborhood_failed.connect(failures.append)
window.show()


def wait(predicate):
    deadline = time.monotonic()+45
    while not predicate():
        assert not failures, failures
        assert time.monotonic() < deadline, 'Workspace UI timed out'
        app.processEvents()
        QTest.qWait(2)


def add(kind):
    controls = window.transform_stack
    controls.type_picker.setCurrentIndex(controls.type_picker.findData(kind))
    controls.add_button.click()


try:
    wait(lambda: window.preview.renderer is not None)
    controls = window.transform_stack
    assert controls.nodes == ()
    assert not hasattr(window, 'preview_tabs') and not hasattr(window, 'comparison_scope')
    assert [a.text() for a in window.menuBar().actions()][:3] == ['File', 'Transform', 'Properties']
    assert [a.text() for a in window.transform_menu.actions()] == ['Open…', 'Save', 'Save As…']
    property_actions = {a.text() for a in window.properties_menu.actions()}
    assert {'Edit…', 'Open…', 'Save', 'Save As…'} <= property_actions
    assert not any(title+'…' in property_actions for title in PropertiesDialog.SECTIONS)
    source = directory / 'one.png'
    other = directory / 'two.png'
    Image.new('RGBA', (48, 32), (210, 140, 40, 255)).save(source)
    Image.new('RGBA', (48, 32), (20, 70, 110, 255)).save(other)
    # Real Java sidecars must never enter the GPU JSON/ZIP loaders or be
    # overwritten by saving GPU settings with the same image stem.
    repository = Path(__file__).resolve().parents[2]
    legacy_files = {}
    for original, destination in (
            (repository / 'default.properties', directory / 'default.properties'),
            (repository / 'NY2.properties', source.with_suffix('.properties')),
            (repository / 'NY2.transform', source.with_suffix('.transform'))):
        shutil.copyfile(original, destination)
        legacy_files[destination] = destination.read_bytes()
    with patch.object(QFileDialog, 'getOpenFileName', return_value=(str(source), '')):
        window.file_menu.actions()[0].trigger()
    assert window.source == source and controls.nodes == ()
    add(Wrap)
    controls.edit_selected({'offset': .27, 'enabled': False})
    add(Crop)
    controls.edit_selected({'left': .21})
    saved_nodes = controls.nodes
    window.set_output_size((97, 73))
    window.samples.setValue(3)
    path = source.with_suffix('.tsetransform')
    with patch.object(QFileDialog, 'getSaveFileName', return_value=(str(path), '')):
        window.transform_menu.actions()[2].trigger()
    assert read_stack(path)[0] == saved_nodes
    controls.edit_selected({'left': .25})
    with patch.object(QFileDialog, 'getSaveFileName', side_effect=AssertionError('Save should reuse its path')):
        window.transform_menu.actions()[1].trigger()
    with patch.object(QFileDialog, 'getOpenFileName', return_value=(str(path), '')):
        window.transform_menu.actions()[0].trigger()
    assert controls.nodes[-1].left == .25
    window.load_path(other)
    assert controls.nodes == ()
    window.recent_menu.actions()[1].trigger()
    assert window.source == source and controls.nodes[-1].left == .25
    assert window.output_state()['width'] == 97 and window.samples.value() == 3
    assert window.recent_files == [str(source), str(other)]

    properties = replace(Properties(), auto_load_transforms=False, canny_size=48, dpi=180,
        foreground=(.2, .1, .7, 1.))
    properties.save(directory / 'default.tseproperties')
    window.load_path(source)
    assert controls.nodes == () and window.dpi.value() == 180
    dialog = PropertiesDialog(properties, 2, window)
    dialog.fields['auto_load_transforms'].setChecked(True)
    dialog.reject()
    assert window.properties.auto_load_transforms is False
    window.apply_properties(properties)
    window.save_properties(path=window.default_properties_path)
    assert Properties.load(window.default_properties_path) == properties

    # A complete saved stack includes accepted geometry. Reopen without any
    # detector/graph regeneration; failed staging leaves every old asset intact.
    add(CannyEdge)
    node = controls.selected_canny()
    assert node.line_color == properties.foreground and node.generation.size == (48, 48)
    controls.canny_generate_button.click()
    generation = window.canny_dialogs[node.drawing_id]
    wait(lambda: not generation.coalesce.isActive() and generation.job and generation.job.status == 'ready')
    generation.refresh()
    generation.continue_button.click()
    wait(lambda: generation.job and generation.job.status == 'ready')
    generation.refresh()
    generation.keep.click()
    window.duplicate_transform()
    window.keep_canny(controls.selected_canny().drawing_id)
    r = window.preview.renderer
    original_nodes = controls.nodes
    original_results = [r.canny_result(n) for n in original_nodes]
    expected = window.preview.export_image((97, 73), 3).tobytes()
    full_path = directory / 'drawing-stack.tsetransform'
    window.preview.in_context(lambda: save_stack(full_path, controls.nodes, window.output_state(), r))
    from tse_gpu.drawing_file import upload_drawing
    calls = []
    def fail_second(renderer, package):
        calls.append(None)
        if len(calls) == 2:
            raise ValueError('Injected second drawing allocation failure')
        return upload_drawing(renderer, package)
    allocated = r.neighborhood.counters.allocated_bytes
    with patch('tse_gpu.drawing_file.upload_drawing', side_effect=fail_second):
        try:
            window.load_transform_path(full_path)
        except ValueError:
            pass
        else:
            raise AssertionError('Staging failure should propagate')
    assert controls.nodes is original_nodes
    assert all(r.canny_result(n) is result for n, result in zip(original_nodes, original_results))
    assert r.neighborhood.counters.allocated_bytes == allocated
    # An automatic stack failure also preserves the currently opened source.
    shutil.copyfile(full_path, other.with_suffix('.tsetransform'))
    window.base_properties = replace(properties, auto_load_transforms=True, use_directory_properties=False)
    previous_source, uploads = window.source, r.upload_count
    calls.clear()
    with patch('tse_gpu.drawing_file.upload_drawing', side_effect=fail_second), \
            patch.object(QMessageBox, 'critical') as error:
        window.load_path(other)
        error.assert_called_once()
    assert window.source == previous_source and r.upload_count == uploads
    assert controls.nodes is original_nodes
    assert r.neighborhood.counters.allocated_bytes == allocated
    counts = r.neighborhood.counters.input_runs, r.pixel_graphs.counters.line_builds
    window.load_transform_path(full_path)
    assert controls.nodes[0].drawing_id != original_nodes[0].drawing_id
    assert window.preview.export_image((97, 73), 3).tobytes() == expected
    assert counts == (r.neighborhood.counters.input_runs, r.pixel_graphs.counters.line_builds)
    assert r.upload_count == 4
    assert all(path.read_bytes() == data for path, data in legacy_files.items())
    app.processEvents()
    window.preview.makeCurrent()
    assert r.ctx.error == 'GL_NO_ERROR'
    window.preview.doneCurrent()
    window.grab().save(str(out / 'workspace-dual-preview.png'))
    window.close()
    app.processEvents()
    assert r.neighborhood.counters.allocated_bytes == 0
    window = Window(settings_dir=settings)
    assert window.recent_files == [str(source), str(other)]
    assert window.properties == properties
    assert window.transform_stack.nodes == ()
    print('Workspace menus, properties, recent files and transform roundtrip passed')
finally:
    window.close()
    temporary.cleanup()
