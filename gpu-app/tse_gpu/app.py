from pathlib import Path
from dataclasses import replace
import sys

import moderngl
from PIL import Image, ImageOps
from PySide6.QtCore import Qt, Signal, QRectF, QRect
from PySide6.QtGui import QSurfaceFormat, QOpenGLContext, QAction, QRegion
from PySide6.QtOpenGLWidgets import QOpenGLWidget
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QHBoxLayout,
    QVBoxLayout, QFormLayout, QGroupBox, QLabel, QPushButton,
    QSpinBox, QComboBox, QCheckBox, QFileDialog, QMessageBox, QScrollArea)

from .renderer import Renderer
from .transform_controls import TransformStack
from .output_settings import OUTPUT_PRESETS
from .overlay_canvas import OverlayCanvas
from .transforms import CannyEdge
from .workspace_actions import WorkspaceActions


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
        self.before_transforms = ()
        self.comparison_panel = None
        self.canny_diagnostic = None
        self.generation_scene = None
        self.editor_scene=None
        self.overlay = OverlayCanvas(self)
        self.before_overlay = OverlayCanvas(self)
        self.before_overlay.hide()
        self.setMinimumSize(320, 240)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.overlay.setGeometry(self.rect())
        self.before_overlay.setGeometry(self.rect())
        self.update_overlay_masks()

    def update_overlay_masks(self):
        if self.comparison_panel is not None:
            panel = self.comparison_panel.geometry()
            self.before_overlay.setMask(QRegion(QRect(0, 0, panel.left(), self.height())))
            self.overlay.setMask(QRegion(QRect(panel.right()+1, 0,
                max(0, self.width()-panel.right()-1), self.height())))

    def image_viewports(self, size):
        """Two squares in one Qt framebuffer, sharing all GPU resources."""
        width, height = size
        if self.comparison_panel is None:
            side = max(1, min(width, height))
            return ((width-side)//2, (height-side)//2, side, side),
        panel = self.comparison_panel.geometry()
        sx = width / self.width()
        # Use the actual FBO dimensions, including fractional Qt device scales.
        end = int(panel.left()*sx)
        start = int((panel.right()+1)*sx)
        result = []
        for left, right in ((0, end), (start, width)):
            side = max(1, min(right-left, height))
            result.append((left+(right-left-side)//2, (height-side)//2, side, side))
        return tuple(result)

    def initializeGL(self):
        try:
            # Always wrap Qt's current context. create_context's process-global
            # cached path switches back to GLX on a second Wayland/EGL widget.
            moderngl.init_context()
            context=moderngl.get_context()
            if context.version_code<330:raise RuntimeError('Desktop OpenGL 3.3 is required.')
            self.renderer = Renderer(context)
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

    def in_context(self,action):
        current=QOpenGLContext.currentContext()==self.context()
        if not current:self.makeCurrent()
        try:return action()
        finally:
            if not current:self.doneCurrent()
            self.update()

    def request_neighborhood(self, node_id, prefix, settings, **kwargs):
        """Queue raster work in this preview's resource owner and GL context."""
        if self.renderer is None:
            raise RuntimeError('GPU unavailable.')
        self.makeCurrent()
        try:
            self.renderer.ctx.detect_framebuffer(self.defaultFramebufferObject()).use()
            job = self.renderer.neighborhood.request(node_id, prefix, settings, **kwargs)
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
                if used<2:used+=graphs.advance(target,max_batches=2-used)
            except Exception as exc:self.neighborhood_failed.emit(str(exc))
            if graphs.busy:self.update()
        editors=self.renderer._editors
        if editors and editors.busy:
            try:
                if used<2:used+=editors.advance(target,max_batches=2-used)
            except Exception as exc:self.neighborhood_failed.emit(str(exc))
            if editors.busy:self.update()
        if self.renderer.texture:
            if self.generation_scene and self.generation_scene.phase == 'raster':
                self.generation_scene.draw(target)
                return
            # Use Qt's actual attachment size. Python's round() differs from
            # Qt's rounding at fractional device scales (e.g. 699×1.5 pixels).
            width, height = target.size
            # The image domain is always the full 1×1 unit square, independent
            # of source aspect ratio, crop bounds and export dimensions.
            viewports = self.image_viewports(target.size)
            left,bottom,side,_ = viewports[-1]
            if self.comparison_panel is not None:
                bx,by,bs,_ = viewports[0]
                self.renderer.draw(target, (bs, bs), self.before_transforms, checker=True,
                    viewport=viewports[0])
                self.before_overlay.set_image_rect(QRectF(bx*self.width()/width,
                    (height-by-bs)*self.height()/height, bs*self.width()/width, bs*self.height()/height))
                self.update_overlay_masks()
            stack = self.transforms if self.display_transforms is None else self.display_transforms
            diagnostic=self.canny_diagnostic
            scene=self.editor_scene
            if scene and scene.session and scene.session.ready:
                self.renderer.editors.draw(scene.session,target,(side,side),scene.region,(left,bottom,side,side),scene.options())
            elif diagnostic and diagnostic[0].valid:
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


class Window(WorkspaceActions, QMainWindow):
    def __init__(self, settings_dir=None):
        super().__init__()
        self.setWindowTitle('Through Strange Eyes · GPU')
        self.resize(1500, 850)
        self.init_workspace(settings_dir)
        self.preview = Preview()
        self.preview.ready.connect(lambda device: self.statusBar().showMessage(f'GPU: {device} · Open an image to begin'))
        self.preview.ready.connect(self.gpu_ready)
        self.preview.failed.connect(self.gpu_error)
        self.source = None
        self.source_size = None
        self.last_saved_size = None
        self.canny_dialogs={}
        self.drawing_editor=None;self.drawing_history=[];self.drawing_position=0

        panel = QWidget()
        panel.setFixedWidth(310)
        stack = QVBoxLayout(panel)
        title = QLabel('THROUGH STRANGE EYES\nGPU image studio')
        title.setStyleSheet('font-size: 18px; font-weight: bold; padding: 10px 0')
        stack.addWidget(title)
        source = QGroupBox('Source image')
        source_layout = QVBoxLayout(source)
        self.source_label = QLabel('Open an image to begin')
        self.source_label.setWordWrap(True)
        source_layout.addWidget(self.source_label)
        open_button = QPushButton('Open image…')
        open_button.clicked.connect(self.open_image)
        source_layout.addWidget(open_button)
        stack.addWidget(source)

        self.transform_stack = TransformStack()
        self.transform_stack.node_factory = lambda kind: self.properties.node(kind)
        self.transform_stack.changed.connect(self.change_transforms)
        self.preview.transforms = self.transform_stack.nodes
        stack.addWidget(self.transform_stack)
        self.transform_stack.generateRequested.connect(self.generate_edges)
        self.transform_stack.reviewRequested.connect(self.review_canny)
        self.transform_stack.editRequested.connect(self.edit_drawing)
        self.transform_stack.keepDrawingRequested.connect(self.keep_canny)
        self.transform_stack.discardDrawingRequested.connect(self.discard_canny)
        self.transform_stack.chainSelectionRequested.connect(self.inspect_canny_chain)
        self.transform_stack.saveDrawingRequested.connect(self.save_canny_drawing)
        self.transform_stack.loadDrawingRequested.connect(self.load_canny_drawing)
        self.transform_stack.duplicateRequested.connect(self.duplicate_transform)

        output = QGroupBox('Render output')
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
        self.save_button.clicked.connect(lambda: self.save_image())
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
        self.controls_panel = scroll
        root = QWidget()
        layout = QVBoxLayout(root)
        headers = QHBoxLayout()
        self.before_label = QLabel('Before')
        self.before_label.setAlignment(Qt.AlignCenter)
        headers.addWidget(self.before_label, 1)
        self.show_guides = QCheckBox('Show controls')
        self.show_guides.setChecked(True)
        self.show_guides.setFixedWidth(332)
        headers.addWidget(self.show_guides)
        self.comparison_label = QLabel()
        self.comparison_label.setAlignment(Qt.AlignCenter)
        self.comparison_label.setWordWrap(True)
        headers.addWidget(self.comparison_label, 1)
        layout.addLayout(headers)
        # The controls are a child of the one GL widget. Its two side viewports
        # share the source texture, program cache, jobs and resource ownership.
        preview_layout = QHBoxLayout(self.preview)
        self.preview_layout = preview_layout
        preview_layout.setContentsMargins(0, 0, 0, 0)
        preview_layout.setSpacing(0)
        preview_layout.addStretch(1)
        preview_layout.addWidget(scroll)
        preview_layout.addStretch(1)
        self.preview.comparison_panel = scroll
        self.preview.before_overlay.show()
        scroll.raise_()
        layout.addWidget(self.preview, 1)
        self.overlay_hint = QLabel()
        self.overlay_hint.setWordWrap(True)
        layout.addWidget(self.overlay_hint)
        self.show_guides.toggled.connect(lambda: self.update_comparison(cancel=True))
        self.transform_stack.selectionChanged.connect(lambda: self.update_comparison(cancel=True))
        self.preview.overlay.edited.connect(self.transform_stack.edit_selected)
        self.preview.before_overlay.edited.connect(self.transform_stack.edit_selected)
        self.update_comparison()
        self.setCentralWidget(root)
        self.create_workspace_menus()
        self.generate_edges_action=QAction('Generate Edges…',self)
        self.generate_edges_action.setShortcut('Ctrl+E');self.generate_edges_action.setEnabled(False)
        self.generate_edges_action.triggered.connect(self.generate_edges)
        self.canny_menu=self.menuBar().addMenu('Canny')
        self.canny_menu.addAction(self.generate_edges_action)
        self.save_drawing_action=QAction('Save Canny Drawing…',self)
        self.load_drawing_action=QAction('Load Canny Drawing…',self)
        self.save_drawing_action.triggered.connect(lambda:self.save_canny_drawing())
        self.load_drawing_action.triggered.connect(lambda:self.load_canny_drawing())
        self.canny_menu.addAction(self.save_drawing_action);self.canny_menu.addAction(self.load_drawing_action)
        self.undo_drawing_action=QAction('Undo drawing change',self);self.undo_drawing_action.setShortcut('Ctrl+Z')
        self.redo_drawing_action=QAction('Redo drawing change',self);self.redo_drawing_action.setShortcut('Ctrl+Y')
        self.undo_drawing_action.triggered.connect(lambda:self.restore_drawing(False))
        self.redo_drawing_action.triggered.connect(lambda:self.restore_drawing(True))
        self.canny_menu.addAction(self.undo_drawing_action);self.canny_menu.addAction(self.redo_drawing_action)
        self.apply_properties(self.properties)
        self.update_canny_controls()

    def duplicate_transform(self):
        from uuid import uuid4
        controls=self.transform_stack;row=controls.list.currentRow()
        if row<0 or self.drawing_editor:return
        node=controls.nodes[row];copy=replace(node)
        if isinstance(node,CannyEdge):
            if controls.max_canny_nodes is not None and sum(isinstance(n,CannyEdge) for n in controls.nodes)>=controls.max_canny_nodes:
                controls.validation_message.setText(f'This GPU supports at most {controls.max_canny_nodes} Canny nodes in one stack.');return
            copy=replace(node,drawing_id=uuid4().hex)
            try:
                def clone():
                    renderer=self.preview.renderer;asset=renderer._canny_drawings.get(node.drawing_id)
                    if asset:
                        renderer.commit_canny(copy,asset[0])
                        renderer._canny_drawings[copy.drawing_id]=(renderer._canny_drawings[copy.drawing_id][0],asset[1])
                self.preview.in_context(clone)
            except Exception as exc:
                controls.validation_message.setText(str(exc));return
        controls.nodes=controls.nodes[:row+1]+(copy,)+controls.nodes[row+1:]
        controls.refresh_list(row+1);controls.changed.emit(controls.nodes)

    def save_canny_drawing(self,drawing_id=None):
        node=self.canny_node(drawing_id) if drawing_id else self.transform_stack.selected_canny()
        if node is None or self.drawing_editor:return
        path,_=QFileDialog.getSaveFileName(self,'Save Canny Drawing','','Canny Drawing (*.tsecanny)')
        if not path:return
        if not Path(path).suffix:path+='.tsecanny'
        try:
            self.save_drawing_path(path,node.drawing_id)
            self.statusBar().showMessage(f'Saved drawing · {path}')
        except Exception as exc:QMessageBox.critical(self,'Could not save drawing',str(exc))

    def save_drawing_path(self,path,drawing_id):
        from .drawing_file import save_drawing
        if self.drawing_editor:raise ValueError('Apply or cancel the editor before saving a drawing.')
        node=self.canny_node(drawing_id)
        self.preview.in_context(lambda:save_drawing(path,node,self.preview.renderer.canny_result(node)))

    def load_canny_drawing(self,drawing_id=None):
        node=self.canny_node(drawing_id) if drawing_id else self.transform_stack.selected_canny()
        if node is None or self.drawing_editor:return
        path,_=QFileDialog.getOpenFileName(self,'Load Canny Drawing','','Canny Drawing (*.tsecanny)')
        if not path:return
        try:
            self.load_drawing_path(path,node.drawing_id)
            self.statusBar().showMessage(f'Loaded drawing · {path}')
        except Exception as exc:QMessageBox.critical(self,'Could not load drawing',str(exc))

    def load_drawing_path(self,path,drawing_id):
        from dataclasses import fields
        from .drawing_file import read_drawing,upload_drawing
        if self.drawing_editor:raise ValueError('Apply or cancel the editor before loading a drawing.')
        package=read_drawing(path,drawing_id)
        def load():
            node,result=upload_drawing(self.preview.renderer,package)
            try:
                dialog=self.canny_dialogs.pop(drawing_id,None)
                if dialog:
                    dialog.reject();dialog.shutdown();dialog.hide();dialog.deleteLater()
                changes={f.name:getattr(node,f.name) for f in fields(CannyEdge) if f.name not in ('drawing_id','enabled')}
                self.commit_drawing(drawing_id,result,**changes)
            finally:result.release()
        self.preview.in_context(load)
        self.update_edge_view();self.preview.update()

    def edit_drawing(self,drawing_id):
        if self.drawing_editor:self.drawing_editor.raise_();return
        from .drawing_editor import DrawingEditor
        try:
            dialog=self.canny_dialogs.get(drawing_id)
            if dialog and dialog.session:dialog.reject()
            self.drawing_editor=DrawingEditor(self,drawing_id)
            self.transform_stack.setEnabled(False);self.show_guides.setEnabled(False)
            self.preview.overlay.set_scene(None,'after',False,True)
            self.preview.before_overlay.set_scene(None,'before',False,True)
            self.comparison_label.setText('Edit Canny drawing · pixel and chain tools')
            self.update_canny_controls()
        except Exception as exc:QMessageBox.critical(self,'Could not edit drawing',str(exc))

    def drawing_snapshot(self,drawing_id):
        renderer=self.preview.renderer;node=self.canny_node(drawing_id)
        asset=renderer._canny_drawings.get(drawing_id)
        return node,asset[0].clone() if asset else None,asset[1] if asset else None

    @staticmethod
    def release_drawing_snapshot(snapshot):
        if snapshot[1]:snapshot[1].release()

    def commit_drawing(self,drawing_id,result,**changes):
        def commit():
            before=self.drawing_snapshot(drawing_id);renderer=self.preview.renderer
            try:
                if result:renderer.commit_canny(replace(self.canny_node(drawing_id),**changes),result)
                else:renderer.remove_canny(drawing_id)
                if result and before[1] and result.input_key==before[1].input_key:
                    renderer._canny_drawings[drawing_id]=(renderer._canny_drawings[drawing_id][0],before[2])
                if changes:self.transform_stack.update_canny(drawing_id,**changes)
                after=self.drawing_snapshot(drawing_id)
            except Exception:self.release_drawing_snapshot(before);raise
            for _,a,b in self.drawing_history[self.drawing_position:]:
                self.release_drawing_snapshot(a);self.release_drawing_snapshot(b)
            self.drawing_history=self.drawing_history[:self.drawing_position]+[(drawing_id,before,after)]
            self.drawing_position+=1
            while len(self.drawing_history)>16:
                _,a,b=self.drawing_history.pop(0);self.release_drawing_snapshot(a);self.release_drawing_snapshot(b);self.drawing_position-=1
        self.preview.in_context(commit);self.update_comparison()

    def restore_drawing(self,redo):
        if self.drawing_editor:return
        index=self.drawing_position if redo else self.drawing_position-1
        if not 0<=index<len(self.drawing_history):return
        uid,before,after=self.drawing_history[index]
        if not any(isinstance(n,CannyEdge) and n.drawing_id==uid for n in self.transform_stack.nodes):return
        def restore():
            node,asset,ack=after if redo else before;renderer=self.preview.renderer
            dialog=self.canny_dialogs.get(uid)
            if dialog and dialog.session:dialog.reject()
            if asset:
                renderer.commit_canny(node,asset)
                renderer._canny_drawings[uid]=(renderer._canny_drawings[uid][0],ack)
            else:renderer.remove_canny(uid)
            rows=list(self.transform_stack.nodes)
            row=next(i for i,n in enumerate(rows) if isinstance(n,CannyEdge) and n.drawing_id==uid)
            rows[row]=node;self.transform_stack.nodes=tuple(rows);self.transform_stack.refresh_list(row)
            self.transform_stack.changed.emit(self.transform_stack.nodes)
            self.drawing_position+=1 if redo else -1
        self.preview.in_context(restore);self.update_comparison()

    def gpu_ready(self,*_):
        maximum=min(self.preview.renderer.ctx.info['GL_MAX_TEXTURE_IMAGE_UNITS']-1,
            self.preview.renderer.ctx.info.get('GL_MAX_FRAGMENT_SHADER_STORAGE_BLOCKS',0)//3,
            self.preview.renderer.ctx.info.get('GL_MAX_SHADER_STORAGE_BUFFER_BINDINGS',0)//3)
        self.transform_stack.canny_available(self.preview.renderer.ctx.version_code>=430 and maximum>0,maximum)
        self.update_canny_controls()
        if self.settings_warning:
            self.statusBar().showMessage(self.settings_warning)

    def gpu_error(self, message):
        self.save_button.setEnabled(False)
        self.statusBar().showMessage(f'GPU initialization failed: {message}')

    def change_transforms(self, nodes):
        if self.preview.renderer:
            current=QOpenGLContext.currentContext()==self.preview.context()
            if not current:self.preview.makeCurrent()
            try:
                for node in nodes:
                    if isinstance(node,CannyEdge) and self.preview.renderer.canny_result(node):
                        self.preview.renderer.canny_styles.get(node)
            except Exception as exc:
                self.transform_stack.nodes=self.preview.transforms
                self.transform_stack.refresh_list(min(self.transform_stack.list.currentRow(),len(self.preview.transforms)-1))
                self.transform_stack.validation_message.setText(str(exc))
                return
            finally:
                if not current:self.preview.doneCurrent()
        self.preview.transforms = nodes
        live={n.drawing_id for n in nodes if isinstance(n,CannyEdge)}
        if self.drawing_editor and self.drawing_editor.drawing_id not in live:self.drawing_editor.reject()
        def prune_history():
            retained=[];position=0
            for index,(uid,a,b) in enumerate(self.drawing_history):
                if uid not in live:self.release_drawing_snapshot(a);self.release_drawing_snapshot(b)
                else:
                    retained.append((uid,a,b));position+=int(index<self.drawing_position)
            self.drawing_history=retained;self.drawing_position=position
        if self.preview.renderer:self.preview.in_context(prune_history)
        for uid in tuple(self.canny_dialogs):
            if uid not in live:self.canny_dialogs.pop(uid).dispose()
        if self.preview.renderer:
            def release_removed():
                for uid in tuple(self.preview.renderer._canny_drawings):
                    if uid not in live:self.preview.renderer.remove_canny(uid)
            self.preview.in_context(release_removed)
        for dialog in self.canny_dialogs.values():
            if self.preview.renderer and self.source:dialog.upstream_changed()
        self.update_comparison()

    def canny_node(self,drawing_id):
        return next(n for n in self.transform_stack.nodes if isinstance(n,CannyEdge) and n.drawing_id==drawing_id)

    def canny_prefix(self,drawing_id):
        nodes=self.transform_stack.nodes
        return nodes[:next(i for i,n in enumerate(nodes) if isinstance(n,CannyEdge) and n.drawing_id==drawing_id)]

    def canny_dialog(self,drawing_id):
        if drawing_id not in self.canny_dialogs:
            from .generate_edges import GenerateEdgesDialog
            dialog=GenerateEdgesDialog(self,drawing_id)
            self.canny_dialogs[drawing_id]=dialog
            dialog.changed.connect(self.update_edge_view)
        return self.canny_dialogs[drawing_id]

    def generate_edges(self,drawing_id=None):
        if self.drawing_editor:return
        node=self.transform_stack.selected_canny()
        if isinstance(drawing_id,str):node=self.canny_node(drawing_id)
        if not self.source or node is None:return
        try:
            dialog=self.canny_dialog(node.drawing_id);dialog.begin()
            self.graph_review_id=node.drawing_id;self.update_comparison(cancel=True)
        except Exception as exc:QMessageBox.critical(self,'Could not generate edges',str(exc))

    def review_canny(self,drawing_id):
        dialog=self.canny_dialog(drawing_id);dialog.begin(review=True)
        self.graph_review_id=drawing_id;self.update_comparison(cancel=True)

    def keep_canny(self,drawing_id):
        node=self.canny_node(drawing_id)
        self.preview.renderer.keep_canny(node,self.canny_prefix(drawing_id))
        self.update_canny_controls();self.update_edge_view()

    def discard_canny(self,drawing_id):
        dialog=self.canny_dialogs.get(drawing_id)
        if dialog and dialog.session:dialog.reject()
        self.commit_drawing(drawing_id,None,chain_styles=())
        if dialog:self.canny_dialogs.pop(drawing_id).dispose()
        for other in self.canny_dialogs.values():other.upstream_changed()
        self.update_canny_controls();self.update_edge_view();self.preview.update()

    def inspect_canny_chain(self,drawing_id,chain_id):
        node=self.canny_node(drawing_id);renderer=self.preview.renderer
        result=renderer.canny_result(node) if renderer else None
        key=None
        if result and 0<=chain_id<result.statistics['chains']:
            import struct
            current=QOpenGLContext.currentContext()==self.preview.context()
            if not current:self.preview.makeCurrent()
            try:
                renderer.ctx.memory_barrier(moderngl.BUFFER_UPDATE_BARRIER_BIT)
                if hasattr(result,'editor_version'):
                    key,kind,color=result.chain_info(chain_id)
                    self.transform_stack.chain_base=(kind,color) if node.use_authored_styles else (0,None)
                else:
                    self.transform_stack.chain_base=(0,None)
                    offset=64+32*result.statistics['geometry_nodes']+32*chain_id
                    data=struct.unpack('8I',result.buffer('geometry_data').read(size=32,offset=offset))
                    if data[0]:key=(data[2],data[3],data[4])
            finally:
                if not current:self.preview.doneCurrent()
        self.transform_stack.set_chain_key(drawing_id,chain_id,key)

    def update_canny_controls(self):
        if not hasattr(self,'generate_edges_action'):return
        node=self.transform_stack.selected_canny();renderer=self.preview.renderer
        available=bool(node and self.source and renderer and renderer.ctx.version_code>=430)
        self.generate_edges_action.setEnabled(available);self.canny_menu.setEnabled(node is not None)
        if self.drawing_editor:self.generate_edges_action.setEnabled(False)
        self.undo_drawing_action.setEnabled(not self.drawing_editor and self.drawing_position>0)
        self.redo_drawing_action.setEnabled(not self.drawing_editor and self.drawing_position<len(self.drawing_history))
        controls=self.transform_stack;controls.canny_generate_button.setEnabled(available)
        result=renderer.canny_result(node) if node and renderer else None
        can_load=bool(node and renderer and renderer.ctx.version_code>=430 and not self.drawing_editor)
        self.load_drawing_action.setEnabled(can_load);controls.canny_load_button.setEnabled(can_load)
        self.save_drawing_action.setEnabled(bool(result and not self.drawing_editor))
        controls.canny_save_button.setEnabled(bool(result and not self.drawing_editor))
        controls.chain_available(node.drawing_id if node else None,result.revision if result else None,
            result.statistics['chains'] if result else 0)
        stale=bool(result and renderer.canny_stale(node,self.canny_prefix(node.drawing_id)))
        controls.canny_review_button.setEnabled(result is not None)
        controls.canny_edit_button.setEnabled(result is not None)
        controls.canny_discard_button.setEnabled(result is not None)
        controls.canny_keep_button.setVisible(stale)
        if result:
            s=result.statistics
            text=f"{s['active_pixels']:,} pixels · {s['chains']:,} chains · {s['fit_segments']:,} fitted segments"
            if node.chain_styles:text+=f'\n{len(node.chain_styles):,} retained chain style overrides.'
            if stale:text+='\nInput changed. Generate Edges or Keep current drawing.'
        else:text='Generate Edges to create this transform’s drawing.' if available else 'Open an image to generate edges. OpenGL 4.3 is required.'
        controls.canny_status.setText(text)

    def end_canny_review(self):
        dialog = self.preview.generation_scene
        if dialog:
            dialog.selection_overlay.hide()
            self.preview_layout.replaceWidget(dialog,self.controls_panel)
            dialog.hide()
            self.controls_panel.show()
            self.preview.comparison_panel = self.controls_panel
            self.preview.generation_scene = None
            self.show_guides.setEnabled(True)
            self.preview.update_overlay_masks()
        self.graph_review_id = None
        self.preview.canny_diagnostic = None
        self.update_comparison(cancel=True)

    def begin_canny_review(self,dialog):
        previous = self.preview.generation_scene
        if previous and previous is not dialog:previous.reject()
        if self.preview.generation_scene is not dialog:
            self.preview_layout.replaceWidget(self.controls_panel,dialog)
            self.controls_panel.hide()
            self.preview.generation_scene = dialog
            self.preview.comparison_panel = dialog
        dialog.show()
        dialog.raise_()
        self.graph_review_id = dialog.node_id
        self.update_comparison(cancel=True)

    def update_edge_view(self):
        self.update_canny_controls()
        if not self.graph_review_id:
            return
        dialog = self.canny_dialogs.get(self.graph_review_id)
        self.preview.canny_diagnostic = dialog.view() if dialog else None
        raw = dialog and dialog.phase == 'raster'
        self.before_label.setText('Canny input · full image · drag the preview outline' if raw else 'Canny input')
        self.comparison_label.setText(('Raw Canny edges · scaled pixels' if dialog.fill_preview.isChecked() else
            'Raw Canny edges · 1:1 working pixels') if raw else 'Canny geometry review')
        self.preview.update()

    def update_comparison(self, cancel=False):
        if self.drawing_editor:
            self.update_canny_controls();self.preview.update();return
        self.update_canny_controls()
        nodes = self.transform_stack.nodes
        row = self.transform_stack.list.currentRow()
        selected = 0 <= row < len(nodes)
        node = nodes[row] if selected else None
        if self.graph_review_id and (not isinstance(node, CannyEdge) or node.drawing_id != self.graph_review_id):
            dialog = self.canny_dialogs.get(self.graph_review_id)
            if dialog and dialog.session:dialog.reject()
            self.graph_review_id = None
        self.preview.before_transforms = nodes[:row] if selected else ()
        self.preview.display_transforms = nodes[:row+1] if selected else nodes
        title = f'{row+1} · {node.title}' + ('' if node.enabled else ' (off)') if selected else 'source image'
        self.before_label.setText(f'Before {title}')
        self.comparison_label.setText(f'After {title}')
        reviewing = self.graph_review_id is not None
        self.show_guides.setEnabled(not reviewing)
        ready = self.preview.renderer is not None and self.preview.renderer.texture is not None
        enabled = bool(self.show_guides.isChecked() and selected and ready and node.enabled and not reviewing)
        self.preview.before_overlay.set_scene(node, 'before', enabled, cancel)
        self.preview.overlay.set_scene(node, 'after', enabled, cancel)
        if reviewing:
            self.overlay_hint.setText('Canny review · Apply or Cancel returns to the transformed image.')
            self.update_edge_view()
        else:
            self.preview.canny_diagnostic = None
            hint = 'Drag coloured lines or handles; Escape cancels a drag. ' if enabled else ''
            self.overlay_hint.setText(hint+'Save PNG exports the complete stack without guides.')
        self.preview.update()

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
            if self.drawing_editor:self.drawing_editor.reject()
            path = Path(path).resolve()
            properties = self.properties_for_image(path)
            transform_path = path.with_suffix('.tsetransform')
            from .transform_file import read_stack
            package = read_stack(transform_path) if properties.auto_load_transforms and transform_path.is_file() else None
            with Image.open(path) as original:
                image = ImageOps.exif_transpose(original).convert('RGBA')
                rgba = image.tobytes()
            def open_source():
                if self.preview.renderer is None:
                    raise RuntimeError('The GPU preview is unavailable. Check your graphics driver.')
                self.preview.renderer.upload(image.size, rgba)
                self.source_size = image.size
                self.original_size_button.setEnabled(True)
                self.source = Path(path)
                self.apply_properties(properties, base=False)
            output = {name: getattr(properties, name) for name in ('width', 'height', 'dpi', 'samples')}
            self.replace_stack(package if package else ((), output, {}), before_publish=open_source)
            self.transform_path = transform_path if package else None
            self.properties_path = path.with_suffix('.tseproperties')
            self.image_save_path = None
            self.source_label.setText(f'{self.source.name}\n{image.width} × {image.height}')
            self.update_comparison(cancel=True)
            self.save_button.setEnabled(True)
            self.save_image_action.setEnabled(True)
            self.save_image_as_action.setEnabled(True)
            self.remember_image(path)
            self.statusBar().showMessage(f'GPU: {self.preview.renderer.device} · Source uploaded once')
        except Exception as exc:
            QMessageBox.critical(self, 'Could not open image', str(exc))

    def save_image(self, save_as=True):
        if not self.source:
            return
        path = None if save_as else self.image_save_path
        if path is None:
            path, _ = QFileDialog.getSaveFileName(self, 'Save rendered image', str(self.source.with_name(self.source.stem + '-gpu.png')), 'PNG image (*.png)')
        if not path:
            return
        path = str(path)
        if not path.lower().endswith('.png'):
            path += '.png'
        try:
            QApplication.setOverrideCursor(Qt.WaitCursor)
            image = self.preview.export_image((self.width_input.value(), self.height_input.value()), self.samples.value())
            image.save(path, format='PNG', dpi=(self.dpi.value(), self.dpi.value()))
            self.image_save_path = Path(path)
            self.last_saved_size = image.size
            self.last_size_button.setEnabled(True)
            self.statusBar().showMessage(f'Saved {path} · {self.samples.value()**2} GPU samples/pixel')
        except Exception as exc:
            QMessageBox.critical(self, 'Could not save image', str(exc))
        finally:
            QApplication.restoreOverrideCursor()

    def closeEvent(self, event):
        if self.drawing_editor:self.drawing_editor.reject()
        def release_history():
            for _,a,b in self.drawing_history:self.release_drawing_snapshot(a);self.release_drawing_snapshot(b)
            self.drawing_history.clear()
        if self.preview.renderer:self.preview.in_context(release_history)
        for dialog in self.canny_dialogs.values():
            if dialog.session:dialog.reject()
            dialog.shutdown()
        self.preview.cleanup()
        super().closeEvent(event)


def main():
    configure_opengl()
    app = QApplication(sys.argv)
    app.setStyle('Fusion')
    window = Window()
    window.show()
    sys.exit(app.exec())
