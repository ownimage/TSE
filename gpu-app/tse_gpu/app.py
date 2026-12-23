from pathlib import Path
import sys

import moderngl
from PIL import Image, ImageOps
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QSurfaceFormat, QAction
from PySide6.QtOpenGLWidgets import QOpenGLWidget
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QHBoxLayout,
    QVBoxLayout, QFormLayout, QGroupBox, QLabel, QPushButton,
    QSpinBox, QFileDialog, QMessageBox, QScrollArea)

from .renderer import Renderer
from .transform_controls import TransformStack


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

    def __init__(self):
        super().__init__()
        self.renderer = None
        self.transforms = ()
        self.setMinimumSize(320, 240)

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

    def paintGL(self):
        if not self.renderer:
            return
        ctx = self.renderer.ctx
        # Qt owns this FBO and may replace it after resizing; never bind FBO 0.
        target = ctx.detect_framebuffer(self.defaultFramebufferObject())
        target.use()
        target.clear(0.10, 0.11, 0.13, 1)
        if self.renderer.texture:
            dpr = self.devicePixelRatioF()
            width, height = round(self.width()*dpr), round(self.height()*dpr)
            # The image domain is always the full 1×1 unit square, independent
            # of source aspect ratio, crop bounds and export dimensions.
            side = max(1, min(width, height))
            self.renderer.draw(target, (side, side), self.transforms, checker=True,
                viewport=((width-side)//2, (height-side)//2, side, side))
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

        output = QGroupBox('3 · Render output')
        form = QFormLayout(output)
        self.width_input = QSpinBox()
        self.height_input = QSpinBox()
        for field in (self.width_input, self.height_input):
            field.setRange(1, 32768)
            field.setValue(1024)
        self.samples = QSpinBox()
        self.samples.setRange(1, 8)
        self.samples.setValue(2)
        self.samples.setSuffix(' × per axis')
        form.addRow('Width', self.width_input)
        form.addRow('Height', self.height_input)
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
        layout.addWidget(self.preview, 1)
        self.setCentralWidget(root)
        for name, shortcut, callback in [('Open image…', 'Ctrl+O', self.open_image), ('Save PNG…', 'Ctrl+Shift+S', self.save_image)]:
            action = QAction(name, self)
            action.setShortcut(shortcut)
            action.triggered.connect(callback)
            self.menuBar().addAction(action)

    def gpu_error(self, message):
        self.save_button.setEnabled(False)
        self.statusBar().showMessage(f'GPU initialization failed: {message}')

    def change_transforms(self, nodes):
        self.preview.transforms = nodes
        self.preview.update()  # Qt coalesces repeated events; no image upload/readback.

    def update_sample_label(self):
        self.sample_label.setText(f'{self.samples.value()**2} samples per output pixel; final dimensions stay as specified.')

    def open_image(self):
        path, _ = QFileDialog.getOpenFileName(self, 'Open image', '', 'Images (*.png *.jpg *.jpeg *.bmp *.tif *.tiff *.webp);;All files (*)')
        if path:
            self.load_path(path)

    def load_path(self, path):
        try:
            with Image.open(path) as original:
                image = ImageOps.exif_transpose(original).convert('RGBA')
                self.preview.load_image(image.size, image.tobytes())
                self.width_input.setValue(image.width)
                self.height_input.setValue(image.height)
            self.source = Path(path)
            self.source_label.setText(f'{self.source.name}\n{image.width} × {image.height}')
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
            image.save(path, format='PNG')
            self.statusBar().showMessage(f'Saved {path} · {self.samples.value()**2} GPU samples/pixel')
        except Exception as exc:
            QMessageBox.critical(self, 'Could not save image', str(exc))
        finally:
            QApplication.restoreOverrideCursor()

    def closeEvent(self, event):
        self.preview.cleanup()
        super().closeEvent(event)


def main():
    configure_opengl()
    app = QApplication(sys.argv)
    app.setStyle('Fusion')
    window = Window()
    window.show()
    sys.exit(app.exec())
