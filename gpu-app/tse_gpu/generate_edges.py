"""Generation and exact draft rollback owned by one Canny transform."""
from dataclasses import replace
from PySide6.QtCore import QTimer,Signal,QSignalBlocker,Qt
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QFormLayout,QHBoxLayout,QPushButton,QComboBox,
    QDoubleSpinBox,QSpinBox,QCheckBox,QLabel,QProgressBar,QScrollArea,QWidget)


STAGES=(('Fitted curves and vertices','fit_curves'),('Curves over ordered chains','fit_compare'),
    ('Quadratic control polygons','fit_controls'),('Straight fits and vertices','fit_lines'),
    ('Ordered chains','chains'),('Nodes and loops','graph'),('Connected components','components'),
    ('Cleaned pixels','cleaned'),('After bristles','bristles'),('After bridges','bridges'),('Classified nodes','nodes'),
    ('After thinning','thin'),('Constructed pixel map','constructed'),('Raw edges','edges'),
    ('Strong / weak candidates','classification'),('Suppressed magnitude','magnitude'),('Gradient magnitude','gradient'),
    ('X gradient','gradient_x'),('Y gradient','gradient_y'),('X convolution','convolution_x'),('Y convolution','convolution_y'),
    ('Normalized luminance','normalized_luminance'),('Luminance','luminance'),('Working input','input'),
    ('Histogram','histogram'),('Contrast remap','contrast_table'))


class GenerateEdgesDialog(QDialog):
    changed=Signal()

    def __init__(self,window,node_id):
        super().__init__(window)
        self.node_id=node_id
        self.window,self.preview=window,window.preview
        self.setWindowTitle('Canny Edge · Generate and fit');self.resize(380,780)
        self.setWindowModality(Qt.WindowModal)
        root=QVBoxLayout(self)
        scroll=QScrollArea();scroll.setWidgetResizable(True);panel=QWidget();scroll.setWidget(panel)
        root.addWidget(scroll);layout=QVBoxLayout(panel)
        note=QLabel('Generate from this Canny transform’s input. Review fitted geometry on the right. Apply commits pixels and curves to normal preview and PNG output.');note.setWordWrap(True);layout.addWidget(note)
        form=QFormLayout();layout.addLayout(form)
        self.width_input=QSpinBox();self.height_input=QSpinBox()
        for c in (self.width_input,self.height_input):c.setRange(1,32768);c.setValue(512)
        form.addRow('Working width',self.width_input);form.addRow('Working height',self.height_input)
        self.radius=self.number(.1001,10,5.61,4);self.kernel=QSpinBox();self.kernel.setRange(2,15);self.kernel.setValue(13)
        self.low=self.number(0,100,1);self.high=self.number(0,100,1)
        form.addRow('Gaussian radius',self.radius);form.addRow('Kernel width',self.kernel)
        form.addRow('Low threshold',self.low);form.addRow('High threshold',self.high)
        self.normalize=QCheckBox();form.addRow('Normalize contrast',self.normalize)
        self.tolerance=self.number(.1,10,1.2,3);self.preference=self.number(.1,100,1.2,3)
        form.addRow('Line Tolerance (pixels)',self.tolerance);form.addRow('Curve Preference',self.preference)
        self.stage=QComboBox()
        for title,value in STAGES:self.stage.addItem(title,value)
        form.addRow('Review stage',self.stage)
        self.region=[]
        for label,value in (('View left',0),('View top',0),('View right',1),('View bottom',1)):
            c=self.number(0,1,value,3);form.addRow(label,c);self.region.append(c);c.valueChanged.connect(self.changed)
        note=QLabel('View bounds zoom into the full working map. Edge detection and connectivity use the whole map.');note.setWordWrap(True);layout.addWidget(note)
        legend=QLabel('Fits: straight amber · quadratic mint\nVertices red · control points violet\nNodes: red · loop starts cyan · branches amber');layout.addWidget(legend)
        layout=root
        self.progress=QProgressBar();layout.addWidget(self.progress)
        self.status=QLabel('Ready to generate.');self.status.setWordWrap(True);layout.addWidget(self.status)
        row=QHBoxLayout();layout.addLayout(row)
        self.generate_button=QPushButton('Generate');self.cancel=QPushButton('Cancel draft');self.cancel.setEnabled(False)
        row.addWidget(self.generate_button);row.addWidget(self.cancel)
        self.refit_button=QPushButton('Refit current chains');layout.addWidget(self.refit_button)
        row=QHBoxLayout();layout.addLayout(row)
        self.keep=QPushButton('Apply');self.revert=QPushButton('Cancel and restore')
        row.addWidget(self.keep);row.addWidget(self.revert)
        self.job,self.accepted,self.opening=None,None,None
        self.opening_settings=None;self.request_error='';self.session=False
        self.accepted_settings=None;self.requested_settings=None
        self.stale=False
        self.last_input=None
        self.coalesce=QTimer(self);self.coalesce.setSingleShot(True);self.coalesce.timeout.connect(self.generate)
        self.poll=QTimer(self);self.poll.setInterval(30);self.poll.timeout.connect(self.refresh);self.poll.start()
        for c in (self.width_input,self.height_input,self.radius,self.kernel,self.low,self.high):c.valueChanged.connect(self.schedule)
        self.normalize.toggled.connect(self.schedule);self.stage.currentIndexChanged.connect(self.changed)
        self.tolerance.valueChanged.connect(self.schedule_fit);self.preference.valueChanged.connect(self.schedule_fit)
        self.refit_button.clicked.connect(self.refit)
        self.generate_button.clicked.connect(self.generate);self.cancel.clicked.connect(self.cancel_job)
        self.keep.clicked.connect(self.accept);self.revert.clicked.connect(self.reject)

    @staticmethod
    def number(low,high,value,decimals=2):
        c=QDoubleSpinBox();c.setDecimals(decimals);c.setRange(low,high);c.setValue(value);return c

    def settings(self):
        return replace(self.node().generation,size=(self.width_input.value(),self.height_input.value()),radius=self.radius.value(),
            kernel_width=self.kernel.value(),low_threshold=self.low.value(),high_threshold=self.high.value(),
            contrast_normalized=self.normalize.isChecked(),legacy_build=True,
            line_tolerance=self.tolerance.value(),curve_preference=self.preference.value())

    def node(self):return self.window.canny_node(self.node_id)

    def prefix(self):return self.window.canny_prefix(self.node_id)

    def load_settings(self,settings):
        for c,value in ((self.width_input,settings.size[0]),(self.height_input,settings.size[1]),
            (self.radius,settings.radius),(self.kernel,settings.kernel_width),
            (self.low,settings.low_threshold),(self.high,settings.high_threshold),
            (self.tolerance,settings.line_tolerance),(self.preference,settings.curve_preference)):
            with QSignalBlocker(c):c.setValue(value)
        with QSignalBlocker(self.normalize):self.normalize.setChecked(settings.contrast_normalized)

    def begin(self):
        self.preview.makeCurrent()
        try:
            owner=self.preview.renderer.pixel_graphs
            if not self.session:
                node=self.node();self.accepted=self.preview.renderer.canny_result(node)
                self.job=None;self.request_error=''
                self.load_settings(node.generation)
                self.opening=owner.pin(self.accepted) if self.accepted else None
                self.opening_settings=node.generation;self.session=True
                self.accepted_settings=node.generation;self.requested_settings=None
                self.last_input=self.preview.renderer.canny_input(self.prefix())
                self.stale=self.preview.renderer.canny_stale(node,self.prefix())
        finally:self.preview.doneCurrent()
        self.show();self.raise_();self.activateWindow()
        self.keep.setEnabled(self.accepted is not None)
        if self.accepted is None or self.stale:self.schedule()

    def schedule(self,*_):
        if self.session and self.window.source:
            self.keep.setEnabled(False);self.coalesce.start(0)

    def schedule_fit(self,*_):
        if self.accepted and (hasattr(self.accepted,'editor_version') or 'input' not in self.accepted.planes) and self.job is None:
            self.keep.setEnabled(False)
            self.status.setText('Refit current chains opens the authored drawing editor. Generate replaces its pixels from the image input.')
        else:self.schedule()

    def upstream_changed(self):
        current=self.preview.renderer.canny_input(self.prefix())
        changed=current!=self.last_input;self.last_input=current
        if self.accepted and self.accepted.valid:
            self.stale=self.preview.renderer.canny_stale(self.node(),self.prefix())
        if self.session and changed:self.schedule()
        self.changed.emit()

    def generate(self):
        if not self.window.source:return
        try:
            settings=self.settings()
            self.job=self.preview.request_pixel_graph(self.node_id,self.prefix(),settings)
            self.requested_settings=settings
            self.request_error='';self.keep.setEnabled(False)
        except Exception as exc:
            self.cancel_job();self.request_error=str(exc);self.status.setText(str(exc))
        self.changed.emit()

    def refit(self):
        # Refit is available only for the displayed detector/grid. Changed input
        # or detector controls belong to Generate, never an implicit redetection.
        if not self.accepted or self.stale:return
        if self.settings().raster_settings()!=self.accepted_settings.raster_settings():
            self.status.setText('Generate the changed detector settings before refitting.');return
        if (hasattr(self.accepted,'editor_version') or 'input' not in self.accepted.planes) and self.job is None:
            settings=self.settings();self.reject();self.window.edit_drawing(self.node_id)
            editor=self.window.drawing_editor
            if editor is None:return
            def apply_settings():
                if self.window.drawing_editor is not editor:return
                if not editor.session.ready or editor.session.busy:QTimer.singleShot(30,apply_settings);return
                editor.gl(lambda:editor.session.fit_settings(line_tolerance=settings.line_tolerance,curve_preference=settings.curve_preference))
            QTimer.singleShot(0,apply_settings);return
        self.generate()

    def refresh(self):
        if not self.session:return
        self.refit_button.setEnabled(bool(self.accepted and not self.stale and
            self.accepted_settings and self.settings().raster_settings()==self.accepted_settings.raster_settings() and
            not (self.job and self.job.status=='pending')))
        if self.request_error:self.status.setText(self.request_error);return
        if not self.job:return
        self.cancel.setEnabled(self.job.status=='pending')
        self.progress.setValue(round(self.job.progress*100))
        if self.job.status=='ready':
            self.keep.setEnabled(True)
            self.accepted_settings=self.requested_settings
            if self.accepted is not self.job.result:self.accepted=self.job.result;self.stale=False;self.changed.emit()
            s=self.accepted.statistics
            self.status.setText('Input changed. Generate Edges again to update this drawing.' if self.stale else
                f"{s['active_pixels']:,} pixels · {s['nodes']:,} nodes · {s['chains']:,} chains\n"
                f"{s['fit_lines']:,} straight fits → {s['fit_segments']:,} segments ({s['fit_curves']:,} quadratics)\n"
                f"Maximum source-chain error: {s['fit_max_error']:.3f} pixels"+
                ('\nLegacy fallback exceeds fitting tolerance.' if s['fit_max_error']>self.accepted.settings.line_tolerance*self.accepted.settings.curve_preference+.001 else ''))
        elif self.job.status=='pending':
            label='Draft · previous drawing displayed' if self.accepted else (
                'Draft raster preview' if self.job.raster_job.status=='ready' else 'Generating edges')
            self.status.setText(label+'\n'+self.job.stage_name)
        elif self.job.status=='failed':self.status.setText(self.job.error);self.keep.setEnabled(self.accepted is not None)
        else:self.status.setText('Draft cancelled. Previous result retained.');self.keep.setEnabled(self.accepted is not None)
        self.changed.emit()

    def view(self):
        result=self.accepted if self.session else self.preview.renderer.canny_result(self.node())
        result=result if result and result.valid else None
        stage=self.stage.currentData()
        if result:
            base=result.base if hasattr(result,'base') else result
            saved='input' not in base.planes
            supported={'fit_curves','fit_compare','fit_controls','fit_lines','chains','graph','components','cleaned'}
            for i in range(self.stage.count()):
                self.stage.model().item(i).setEnabled(not saved or self.stage.itemData(i) in supported)
            if saved and stage not in supported:
                self.stage.setCurrentIndex(0);stage='fit_curves'
        # Show an explicitly labelled draft raster during the first graph build.
        if result is None and self.job and self.job.status=='pending' and self.job.raster_job.status=='ready':
            result=self.job.raster_job.result;stage='edges'
        region=tuple(c.value() for c in self.region)
        if result and region[0]<region[2] and region[1]<region[3]:return result,stage,region
        return None

    def cancel_job(self):
        self.coalesce.stop()
        if self.job and self.job.status=='pending':self.preview.cancel_neighborhood(self.job)
        self.keep.setEnabled(self.accepted is not None)
        self.changed.emit()

    def _release_opening(self):
        if self.opening:self.opening.release();self.opening=None
        self.session=False

    def accept(self):
        if self.coalesce.isActive() or (self.job and self.job.status=='pending'):return
        if not self.accepted or not self.accepted.valid:return
        current=self.preview.renderer.canny_input(self.prefix())
        existing=self.accepted is self.preview.renderer.canny_result(self.node())
        if not existing and (self.accepted.input_key[0],self.accepted.input_key[3])!=current:
            self.status.setText('Input changed. Generate Edges again before applying.');return
        settings=self.accepted_settings
        self.preview.makeCurrent()
        try:
            if not existing:self.window.commit_drawing(self.node_id,self.accepted,generation=settings,use_authored_styles=True)
            self._release_opening()
        except Exception as exc:
            self.status.setText(str(exc));return
        finally:self.preview.doneCurrent()
        if existing:self.window.transform_stack.update_canny(self.node_id,generation=settings)
        self.accepted=self.preview.renderer.canny_result(self.node())
        self.job=None;self.load_settings(settings)
        self.window.end_canny_review()
        self.changed.emit()
        super().accept()

    def reject(self):
        self.cancel_job()
        self.preview.makeCurrent()
        try:
            if self.session:
                self.preview.renderer.pixel_graphs.restore(self.node_id,self.opening)
                self.accepted=self.preview.renderer.canny_result(self.node())
                self.load_settings(self.opening_settings)
                self.job=None;self._release_opening()
        finally:self.preview.doneCurrent()
        if self.accepted:
            s=self.accepted.statistics
            self.status.setText(f"{s['active_pixels']:,} pixels · {s['nodes']:,} nodes · {s['chains']:,} chains")
            self.upstream_changed()
        else:self.status.setText('Generate Edges to review pixels and chains.')
        self.window.end_canny_review()
        self.changed.emit();super().reject()

    def source_changed(self):
        self.cancel_job()
        self.preview.makeCurrent()
        try:
            if self.opening:self.opening.release();self.opening=None
        finally:self.preview.doneCurrent()
        self.accepted=self.preview.renderer.canny_result(self.node());self.job=None
        self.session=False;self.request_error='';self.hide();self.changed.emit()
        self.progress.setValue(0);self.status.setText('Input changed. Generate Edges or Keep current drawing.');self.stale=True

    def shutdown(self):
        self.coalesce.stop();self.poll.stop()

    def dispose(self):
        self.shutdown();self.cancel_job()
        self.preview.makeCurrent()
        try:self._release_opening();self.preview.renderer.remove_canny(self.node_id)
        finally:self.preview.doneCurrent()
        self.accepted=self.job=None;self.hide();self.deleteLater()
