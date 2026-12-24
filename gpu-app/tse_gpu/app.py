from pathlib import Path
import sys

import moderngl
from PIL import Image, ImageOps
from PySide6.QtCore import Qt, Signal, QRectF
from PySide6.QtGui import QSurfaceFormat, QOpenGLContext, QAction
from PySide6.QtOpenGLWidgets import QOpenGLWidget
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QHBoxLayout,
    QVBoxLayout, QFormLayout, QGroupBox, QLabel, QPushButton,
    QSpinBox, QComboBox, QCheckBox, QTabBar, QFileDialog, QMessageBox, QScrollArea)

from .renderer import Renderer
from .transform_controls import TransformStack
from .output_settings import OUTPUT_PRESETS
from .overlay_canvas import OverlayCanvas
from .overlay_controls import guides


def configure_opengl():
    fmt = QSurfaceFormat()
    fmt.setVersion(3, 3)
    fmt.setProfile(QSurfaceFormat.CoreProfile)
    fmt.setDepthBufferSize(0)
    fmt.setStencilBufferSize(0)
    QSurfaceFormat.setDefaultFormat(fmt)


class Preview(QOpenGLWidget):
    ready = Signal(str)
    failed = Signal(str)
    neighborhood_failed = Signal(str)

    def __init__(self):
        super().__init__()
        # Probe after QApplication exists. Keep 3.3 usable on older devices;
        # prefer 4.3 for the real compute stages in this same widget/context.
        probe = QOpenGLContext()
        fmt = QSurfaceFormat.defaultFormat()
        fmt.setVersion(4, 3)
        probe.setFormat(fmt)
        if probe.create() and not probe.isOpenGLES():
            actual = probe.format()
            if (actual.majorVersion(), actual.minorVersion()) >= (4, 3):
                self.setFormat(actual)
        self.renderer = None
        self.transforms = ()
        self.display_transforms = None
        self.canny_diagnostic = None
        self.overlay = OverlayCanvas(self)
        self.setMinimumSize(320, 240)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.overlay.setGeometry(self.rect())

    def initializeGL(self):
        try:
            self.renderer = Renderer(moderngl.create_context(require=330))
            device = self.renderer.device
            if any(s in device.lower() for s in ('llvmpipe', 'softpipe', 'software', 'gdi generic', 'swiftshader')):
                raise RuntimeError(f'Hardware GPU required; detected {device}.')
            self.context().aboutToBeDestroyed.connect(self.cleanup)
            self.ready.emit(device)
        except Exception as exc:
            if self.renderer:
                self.renderer.release()
                self.renderer = None
            self.failed.emit(str(exc))

    def cleanup(self):
        if self.renderer:
            self.makeCurrent()
            self.renderer.release()
            self.renderer = None
            self.doneCurrent()

    def load_image(self, size, rgba):
        if self.renderer is None:
            raise RuntimeError('The GPU preview is unavailable. Check your graphics driver.')
        self.makeCurrent()
        try:
            self.renderer.upload(size, rgba)
        finally:
            self.doneCurrent()
        self.update()

    def request_neighborhood(self, node_id, prefix, settings):
        """Internal stage API; no unfinished Canny transform is shown in the UI."""
        if self.renderer is None:
            raise RuntimeError('GPU unavailable.')
        self.makeCurrent()
        try:
            self.renderer.ctx.detect_framebuffer(self.defaultFramebufferObject()).use()
            job = self.renderer.neighborhood.request(node_id, prefix, settings)
        finally:
            self.doneCurrent()
        self.update()
        return job

    def cancel_neighborhood(self, job):
        self.makeCurrent()
        try:
            if self.renderer is None or job.owner.renderer is not self.renderer:
                raise ValueError('Job does not belong to this preview context.')
            job.cancel()
        finally:
            self.doneCurrent()
        self.update()

    def request_pixel_graph(self,node_id,prefix,settings):
        if self.renderer is None:raise RuntimeError('GPU unavailable.')
        self.makeCurrent()
        try:
            self.renderer.ctx.detect_framebuffer(self.defaultFramebufferObject()).use()
            job=self.renderer.pixel_graphs.request(node_id,prefix,settings)
        finally:self.doneCurrent()
        self.update();return job

    def paintGL(self):
        if not self.renderer:
            return
        ctx = self.renderer.ctx
        # Qt owns this FBO and may replace it after resizing; never bind FBO 0.
        target = ctx.detect_framebuffer(self.defaultFramebufferObject())
        target.use()
        target.clear(0.10, 0.11, 0.13, 1)
        stages = self.renderer._neighborhood
        used=0
        if stages and stages.busy:
            try:
                used=stages.advance(target, max_batches=2)
            except Exception as exc:
                self.neighborhood_failed.emit(str(exc))
            if stages.busy:
                self.update()
        graphs=self.renderer._pixel_graphs
        if graphs and graphs.busy:
            try:
                if used<2:graphs.advance(target,max_batches=2-used)
            except Exception as exc:self.neighborhood_failed.emit(str(exc))
            if graphs.busy:self.update()
        if self.renderer.texture:
            # Use Qt's actual attachment size. Python's round() differs from
            # Qt's rounding at fractional device scales (e.g. 699×1.5 pixels).
            width, height = target.size
            # The image domain is always the full 1×1 unit square, independent
            # of source aspect ratio, crop bounds and export dimensions.
            side = max(1, min(width, height))
            left,bottom = (width-side)//2,(height-side)//2
            stack = self.transforms if self.display_transforms is None else self.display_transforms
            diagnostic=self.canny_diagnostic
            if diagnostic and diagnostic[0].valid:
                result,stage,region=diagnostic
                self.renderer.draw_canny_stage(target,(side,side),result,stage,region,
                                               viewport=(left,bottom,side,side))
            else:
                self.renderer.draw(target, (side, side), stack, checker=True,
                    viewport=(left,bottom,side,side))
            sx,sy = self.width()/width,self.height()/height
            self.overlay.set_image_rect(QRectF(left*sx,(height-bottom-side)*sy,side*sx,side*sy))
        # Borrowed Qt FBO wrappers must not be released (Qt owns the GL resource).

    def export_image(self, size, samples):
        if not self.renderer:
            raise RuntimeError('GPU unavailable.')
        self.makeCurrent()
        try:
            rgba = self.renderer.export_rgba(size, self.transforms, samples)
            return Image.frombytes('RGBA', size, rgba, 'raw', 'RGBA', 0, -1)
        finally:
            self.renderer.ctx.detect_framebuffer(self.defaultFramebufferObject()).use()
            self.doneCurrent()
            self.update()


class Window(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle('Through Strange Eyes · GPU')
        self.resize(1160, 760)
        self.preview = Preview()
        self.preview.ready.connect(lambda device: self.statusBar().showMessage(f'GPU: {device} · Open an image to begin'))
        self.preview.failed.connect(self.gpu_error)
        self.source = None
        self.source_size = None
        self.last_saved_size = None

        panel = QWidget()
        panel.setFixedWidth(310)
        stack = QVBoxLayout(panel)
        title = QLabel('THROUGH STRANGE EYES\nGPU image studio')
        title.setStyleSheet('font-size: 18px; font-weight: bold; padding: 10px 0')
        stack.addWidget(title)
        source = QGroupBox('1 · Source image')
        source_layout = QVBoxLayout(source)
        self.source_label = QLabel('Open an image to begin')
        self.source_label.setWordWrap(True)
        source_layout.addWidget(self.source_label)
        open_button = QPushButton('Open image…')
        open_button.clicked.connect(self.open_image)
        source_layout.addWidget(open_button)
        stack.addWidget(source)

        self.transform_stack = TransformStack()
        self.transform_stack.changed.connect(self.change_transforms)
        self.preview.transforms = self.transform_stack.nodes
        stack.addWidget(self.transform_stack)
        self.generate_edges_button=QPushButton('Generate Edges…')
        self.generate_edges_button.setEnabled(False)
        self.generate_edges_button.clicked.connect(self.generate_edges)
        stack.addWidget(self.generate_edges_button)
        self.edge_dialog=None

        output = QGroupBox('3 · Render output')
        form = QFormLayout(output)
        form.setRowWrapPolicy(QFormLayout.WrapLongRows)
        self.output_preset = QComboBox()
        self.output_preset.addItem('Custom pixels')
        self.output_preset.addItems([preset.title for preset in OUTPUT_PRESETS])
        self.output_preset.currentIndexChanged.connect(self.update_output_preset)
        self.dpi = QSpinBox()
        self.dpi.setRange(30, 1000)
        self.dpi.setValue(300)
        self.dpi.valueChanged.connect(self.update_output_preset)
        form.addRow('Size preset', self.output_preset)
        form.addRow('DPI', self.dpi)
        self.width_input = QSpinBox()
        self.height_input = QSpinBox()
        for field in (self.width_input, self.height_input):
            field.setRange(1, 100000)
            field.setValue(1024)
        self.samples = QSpinBox()
        self.samples.setRange(1, 8)
        self.samples.setValue(2)
        self.samples.setSuffix(' × per axis')
        form.addRow('Width', self.width_input)
        form.addRow('Height', self.height_input)
        size_actions = QHBoxLayout()
        self.original_size_button = QPushButton('Original size')
        self.original_size_button.setEnabled(False)
        self.original_size_button.clicked.connect(self.use_original_size)
        self.last_size_button = QPushButton('Last saved size')
        self.last_size_button.setEnabled(False)
        self.last_size_button.clicked.connect(lambda: self.set_output_size(self.last_saved_size))
        size_actions.addWidget(self.original_size_button)
        size_actions.addWidget(self.last_size_button)
        form.addRow(size_actions)
        form.addRow('Supersampling', self.samples)
        self.sample_label = QLabel()
        self.samples.valueChanged.connect(self.update_sample_label)
        self.update_sample_label()
        self.sample_label.setWordWrap(True)
        form.addRow(self.sample_label)
        self.save_button = QPushButton('Save PNG…')
        self.save_button.setEnabled(False)
        self.save_button.clicked.connect(self.save_image)
        form.addRow(self.save_button)
        stack.addWidget(output)
        hint = QLabel('Preview uses one sample per pixel. Export evaluates the transform at every subpixel sample.')
        hint.setWordWrap(True)
        stack.addWidget(hint)
        stack.addStretch()
        scroll = QScrollArea()
        scroll.setWidget(panel)
        scroll.setWidgetResizable(True)
        scroll.setFixedWidth(332)
        root = QWidget()
        layout = QHBoxLayout(root)
        layout.addWidget(scroll)
        comparison = QVBoxLayout()
        view_options = QHBoxLayout()
        self.comparison_scope = QComboBox()
        self.comparison_scope.addItems(['Selected transform','Whole stack'])
        self.comparison_scope.setAccessibleName('Before and After comparison scope')
        view_options.addWidget(QLabel('Compare'))
        view_options.addWidget(self.comparison_scope)
        view_options.addStretch()
        self.show_guides = QCheckBox('Show controls')
        self.show_guides.setChecked(True)
        view_options.addWidget(self.show_guides)
        comparison.addLayout(view_options)
        self.preview_tabs = QTabBar()
        self.preview_tabs.addTab('Before')
        self.preview_tabs.addTab('After')
        self.preview_tabs.addTab('Edges')
        self.preview_tabs.setCurrentIndex(1)
        comparison.addWidget(self.preview_tabs)
        self.comparison_label = QLabel()
        self.comparison_label.setWordWrap(True)
        comparison.addWidget(self.comparison_label)
        comparison.addWidget(self.preview,1)
        self.overlay_hint = QLabel()
        self.overlay_hint.setWordWrap(True)
        comparison.addWidget(self.overlay_hint)
        layout.addLayout(comparison,1)
        self.comparison_scope.currentIndexChanged.connect(lambda: self.update_comparison(cancel=True))
        self.preview_tabs.currentChanged.connect(lambda: self.update_comparison(cancel=True))
        self.show_guides.toggled.connect(lambda: self.update_comparison(cancel=True))
        self.transform_stack.selectionChanged.connect(lambda: self.update_comparison(cancel=True))
        self.preview.overlay.edited.connect(self.transform_stack.edit_selected)
        self.update_comparison()
        self.setCentralWidget(root)
        for name, shortcut, callback in [('Open image…', 'Ctrl+O', self.open_image), ('Save PNG…', 'Ctrl+Shift+S', self.save_image)]:
            action = QAction(name, self)
            action.setShortcut(shortcut)
            action.triggered.connect(callback)
            self.menuBar().addAction(action)
        self.generate_edges_action=QAction('Generate Edges…',self)
        self.generate_edges_action.setShortcut('Ctrl+E');self.generate_edges_action.setEnabled(False)
        self.generate_edges_action.triggered.connect(self.generate_edges)
        self.menuBar().addAction(self.generate_edges_action)

    def gpu_error(self, message):
        self.save_button.setEnabled(False)
        self.statusBar().showMessage(f'GPU initialization failed: {message}')

    def change_transforms(self, nodes):
        self.preview.transforms = nodes
        if self.edge_dialog:
            self.edge_dialog.upstream_changed()
        self.update_comparison()

    def generate_edges(self):
        if not self.source:return
        try:
            if self.edge_dialog is None:
                from .generate_edges import GenerateEdgesDialog
                self.edge_dialog=GenerateEdgesDialog(self)
                self.edge_dialog.changed.connect(self.update_edge_view)
            self.edge_dialog.begin()
            self.preview_tabs.setCurrentIndex(2);self.update_edge_view()
        except Exception as exc:QMessageBox.critical(self,'Could not generate edges',str(exc))

    def update_edge_view(self):
        if self.preview_tabs.currentIndex()!=2:return
        self.preview.canny_diagnostic=self.edge_dialog.view() if self.edge_dialog else None
        self.comparison_label.setText(self.edge_dialog.status.text() if self.edge_dialog else 'Generate Edges to review pixels and chains.')
        self.preview.update()

    def update_comparison(self, cancel=False):
        edges=self.preview_tabs.currentIndex()==2
        self.comparison_scope.setEnabled(not edges);self.show_guides.setEnabled(not edges)
        if edges:
            self.preview.overlay.set_scene(None,'after',False,cancel)
            self.overlay_hint.setText('Review pixels, nodes and ordered chains here. Save PNG uses the image transform stack.')
            self.update_edge_view();return
        self.preview.canny_diagnostic=None
        nodes = self.transform_stack.nodes
        row = self.transform_stack.list.currentRow()
        side = 'before' if self.preview_tabs.currentIndex() == 0 else 'after'
        selected = 0 <= row < len(nodes)
        node = nodes[row] if selected else None
        whole = self.comparison_scope.currentIndex() == 1
        if whole:
            self.preview.display_transforms = () if side == 'before' else nodes
            self.comparison_label.setText('Original source' if side == 'before' else 'Complete stack result')
            local = selected and (row == 0 if side == 'before' else row == len(nodes)-1)
        elif selected:
            self.preview.display_transforms = nodes[:row] if side == 'before' else nodes[:row+1]
            self.comparison_label.setText(f'{side.capitalize()} {row+1} · {node.title}' + ('' if node.enabled else ' (off)'))
            local = True
        else:
            self.preview.display_transforms = ()
            self.comparison_label.setText('Source image · no transform selected')
            local = False
        ready = self.preview.renderer is not None and self.preview.renderer.texture is not None
        enabled = self.show_guides.isChecked() and local and ready and node.enabled
        self.preview.overlay.set_scene(node,side,enabled,cancel)
        if selected and not node.enabled:
            hint = 'This transform is off. Check its row to use it again.'
        elif whole and selected and not local and self.show_guides.isChecked():
            hint = 'Choose Selected transform to edit its controls on the image.'
        elif enabled and any(item.draggable for item in guides(node,side)):
            hint = 'Drag colored lines or handles; Escape cancels a drag.'
        elif enabled and any(item.draggable for item in guides(node,'after' if side == 'before' else 'before')):
            hint = 'Draggable controls for this transform are on the other tab.'
        else:
            hint = ''
        self.overlay_hint.setText((hint+'  ' if hint else '')+'Save PNG always exports the complete stack without guides.')
        self.preview.update()  # Qt coalesces repeated events; no image upload/readback.

    def update_sample_label(self):
        self.sample_label.setText(f'{self.samples.value()**2} samples per output pixel; final dimensions stay as specified.')

    def update_output_preset(self):
        index = self.output_preset.currentIndex()
        custom = index == 0
        self.width_input.setEnabled(custom)
        self.height_input.setEnabled(custom)
        if not custom:
            width, height = OUTPUT_PRESETS[index - 1].pixels(self.dpi.value())
            self.width_input.setValue(width)
            self.height_input.setValue(height)

    def set_output_size(self, size):
        if size:
            self.output_preset.setCurrentIndex(0)
            self.width_input.setValue(size[0])
            self.height_input.setValue(size[1])

    def use_original_size(self):
        self.set_output_size(self.source_size)

    def open_image(self):
        path, _ = QFileDialog.getOpenFileName(self, 'Open image', '', 'Images (*.png *.jpg *.jpeg *.bmp *.tif *.tiff *.webp);;All files (*)')
        if path:
            self.load_path(path)

    def load_path(self, path):
        try:
            with Image.open(path) as original:
                image = ImageOps.exif_transpose(original).convert('RGBA')
                self.preview.load_image(image.size, image.tobytes())
                self.source_size = image.size
                self.use_original_size()
                self.original_size_button.setEnabled(True)
            self.source = Path(path)
            available=self.preview.renderer.ctx.version_code>=430
            self.generate_edges_button.setEnabled(available);self.generate_edges_action.setEnabled(available)
            self.generate_edges_button.setToolTip('Review pixels, nodes and ordered chains.' if available else 'Generate Edges requires desktop OpenGL 4.3.')
            if self.edge_dialog:self.edge_dialog.source_changed()
            self.source_label.setText(f'{self.source.name}\n{image.width} × {image.height}')
            self.update_comparison(cancel=True)
            self.save_button.setEnabled(True)
            self.statusBar().showMessage(f'GPU: {self.preview.renderer.device} · Source uploaded once')
        except Exception as exc:
            QMessageBox.critical(self, 'Could not open image', str(exc))

    def save_image(self):
        if not self.source:
            return
        path, _ = QFileDialog.getSaveFileName(self, 'Save rendered image', str(self.source.with_name(self.source.stem + '-gpu.png')), 'PNG image (*.png)')
        if not path:
            return
        if not path.lower().endswith('.png'):
            path += '.png'
        try:
            QApplication.setOverrideCursor(Qt.WaitCursor)
            image = self.preview.export_image((self.width_input.value(), self.height_input.value()), self.samples.value())
            image.save(path, format='PNG', dpi=(self.dpi.value(), self.dpi.value()))
            self.last_saved_size = image.size
            self.last_size_button.setEnabled(True)
            self.statusBar().showMessage(f'Saved {path} · {self.samples.value()**2} GPU samples/pixel')
        except Exception as exc:
            QMessageBox.critical(self, 'Could not save image', str(exc))
        finally:
            QApplication.restoreOverrideCursor()

    def closeEvent(self, event):
        if self.edge_dialog:self.edge_dialog.shutdown()
        self.preview.cleanup()
        super().closeEvent(event)


def main():
    configure_opengl()
    app = QApplication(sys.argv)
    app.setStyle('Fusion')
    window = Window()
    window.show()
    sys.exit(app.exec())
