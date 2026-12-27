from pathlib import Path
from dataclasses import replace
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
from .transforms import CannyEdge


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
        self.editor_scene=None
        self.overlay = OverlayCanvas(self)
        self.setMinimumSize(320, 240)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.overlay.setGeometry(self.rect())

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
            # Use Qt's actual attachment size. Python's round() differs from
            # Qt's rounding at fractional device scales (e.g. 699×1.5 pixels).
            width, height = target.size
            # The image domain is always the full 1×1 unit square, independent
            # of source aspect ratio, crop bounds and export dimensions.
            side = max(1, min(width, height))
            left,bottom = (width-side)//2,(height-side)//2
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


class Window(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle('Through Strange Eyes · GPU')
        self.resize(1160, 760)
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
        self.transform_stack.generateRequested.connect(self.generate_edges)
        self.transform_stack.reviewRequested.connect(self.review_canny)
        self.transform_stack.editRequested.connect(self.edit_drawing)
        self.transform_stack.keepDrawingRequested.connect(self.keep_canny)
        self.transform_stack.discardDrawingRequested.connect(self.discard_canny)
        self.transform_stack.chainSelectionRequested.connect(self.inspect_canny_chain)
        self.transform_stack.saveDrawingRequested.connect(self.save_canny_drawing)
        self.transform_stack.loadDrawingRequested.connect(self.load_canny_drawing)
        self.transform_stack.duplicateRequested.connect(self.duplicate_transform)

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
        self.preview_tabs.addTab('Canny graph')
        self.preview_tabs.setTabEnabled(2,False)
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
            self.transform_stack.setEnabled(False);self.preview_tabs.setEnabled(False)
            self.comparison_scope.setEnabled(False);self.show_guides.setEnabled(False)
            self.preview.overlay.set_scene(None,'after',False,True)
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
            self.preview_tabs.setCurrentIndex(2);self.update_edge_view()
        except Exception as exc:QMessageBox.critical(self,'Could not generate edges',str(exc))

    def review_canny(self,drawing_id):
        self.canny_dialog(drawing_id)
        self.preview_tabs.setCurrentIndex(2);self.update_edge_view()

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

    def update_edge_view(self):
        self.update_canny_controls()
        if self.preview_tabs.currentIndex()!=2:return
        node=self.transform_stack.selected_canny()
        dialog=self.canny_dialogs.get(node.drawing_id) if node else None
        self.preview.canny_diagnostic=dialog.view() if dialog else None
        self.comparison_label.setText(dialog.status.text() if dialog and dialog.session else self.transform_stack.canny_status.text())
        self.preview.update()

    def update_comparison(self, cancel=False):
        if self.drawing_editor:
            self.update_canny_controls();self.preview.update();return
        selected_canny=self.transform_stack.selected_canny()
        self.preview_tabs.setTabEnabled(2,selected_canny is not None)
        if self.preview_tabs.currentIndex()==2 and selected_canny is None:
            self.preview_tabs.setCurrentIndex(1);return
        self.update_canny_controls()
        edges=self.preview_tabs.currentIndex()==2
        self.comparison_scope.setEnabled(not edges);self.show_guides.setEnabled(not edges)
        if edges:
            self.preview.overlay.set_scene(None,'after',False,cancel)
            self.overlay_hint.setText('Node-local graph review. Save PNG includes the applied Canny drawing from the complete transform stack.')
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
            if self.drawing_editor:self.drawing_editor.reject()
            with Image.open(path) as original:
                image = ImageOps.exif_transpose(original).convert('RGBA')
                self.preview.load_image(image.size, image.tobytes())
                self.source_size = image.size
                self.use_original_size()
                self.original_size_button.setEnabled(True)
            self.source = Path(path)
            for dialog in self.canny_dialogs.values():dialog.source_changed()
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
        if self.drawing_editor:self.drawing_editor.reject()
        def release_history():
            for _,a,b in self.drawing_history:self.release_drawing_snapshot(a);self.release_drawing_snapshot(b)
            self.drawing_history.clear()
        if self.preview.renderer:self.preview.in_context(release_history)
        for dialog in self.canny_dialogs.values():dialog.shutdown()
        self.preview.cleanup()
        super().closeEvent(event)


def main():
    configure_opengl()
    app = QApplication(sys.argv)
    app.setStyle('Fusion')
    window = Window()
    window.show()
    sys.exit(app.exec())
