"""Visible generation controls using the main window's existing GPU preview."""
from PySide6.QtCore import QTimer,Signal,QSignalBlocker
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QFormLayout,QHBoxLayout,QPushButton,QComboBox,
    QDoubleSpinBox,QSpinBox,QCheckBox,QLabel,QProgressBar)
from .pixel_graph import GraphSettings
from .shader_nodes import uniforms


STAGES=(('Ordered chains','chains'),('Nodes and loops','graph'),('Connected components','components'),
    ('Cleaned pixels','cleaned'),('After bristles','bristles'),('After bridges','bridges'),('Classified nodes','nodes'),
    ('After thinning','thin'),('Constructed pixel map','constructed'),('Raw edges','edges'),
    ('Strong / weak candidates','classification'),('Suppressed magnitude','magnitude'),('Gradient magnitude','gradient'),
    ('X gradient','gradient_x'),('Y gradient','gradient_y'),('X convolution','convolution_x'),('Y convolution','convolution_y'),
    ('Normalized luminance','normalized_luminance'),('Luminance','luminance'),('Working input','input'),
    ('Histogram','histogram'),('Contrast remap','contrast_table'))


class GenerateEdgesDialog(QDialog):
    changed=Signal()
    node_id='main-edge-drawing'

    def __init__(self,window):
        super().__init__(window)
        self.window,self.preview=window,window.preview
        self.setWindowTitle('Generate Edges');self.resize(320,780)
        layout=QVBoxLayout(self)
        note=QLabel('Generate from the complete current transform stack. Review the result in the Edges tab.');note.setWordWrap(True);layout.addWidget(note)
        form=QFormLayout();layout.addLayout(form)
        self.width_input=QSpinBox();self.height_input=QSpinBox()
        for c in (self.width_input,self.height_input):c.setRange(1,32768);c.setValue(512)
        form.addRow('Working width',self.width_input);form.addRow('Working height',self.height_input)
        self.radius=self.number(.1001,10,5.61,4);self.kernel=QSpinBox();self.kernel.setRange(2,15);self.kernel.setValue(13)
        self.low=self.number(0,100,1);self.high=self.number(0,100,1)
        form.addRow('Gaussian radius',self.radius);form.addRow('Kernel width',self.kernel)
        form.addRow('Low threshold',self.low);form.addRow('High threshold',self.high)
        self.normalize=QCheckBox();form.addRow('Normalize contrast',self.normalize)
        self.stage=QComboBox()
        for title,value in STAGES:self.stage.addItem(title,value)
        form.addRow('Review stage',self.stage)
        self.region=[]
        for label,value in (('View left',0),('View top',0),('View right',1),('View bottom',1)):
            c=self.number(0,1,value,3);form.addRow(label,c);self.region.append(c);c.valueChanged.connect(self.changed)
        note=QLabel('View bounds zoom into the full working map. Edge detection and connectivity use the whole map.');note.setWordWrap(True);layout.addWidget(note)
        legend=QLabel('Nodes: red · Loop starts: cyan\nAdditional branch nodes: amber');layout.addWidget(legend)
        self.progress=QProgressBar();layout.addWidget(self.progress)
        self.status=QLabel('Ready to generate.');self.status.setWordWrap(True);layout.addWidget(self.status)
        row=QHBoxLayout();layout.addLayout(row)
        self.generate_button=QPushButton('Generate');self.cancel=QPushButton('Cancel draft');self.cancel.setEnabled(False)
        row.addWidget(self.generate_button);row.addWidget(self.cancel)
        row=QHBoxLayout();layout.addLayout(row)
        self.keep=QPushButton('Keep and close');self.revert=QPushButton('Cancel and restore')
        row.addWidget(self.keep);row.addWidget(self.revert)
        self.job,self.accepted,self.opening=None,None,None
        self.opening_settings=None;self.request_error='';self.session=False
        self.stale=False
        self.coalesce=QTimer(self);self.coalesce.setSingleShot(True);self.coalesce.timeout.connect(self.generate)
        self.poll=QTimer(self);self.poll.setInterval(30);self.poll.timeout.connect(self.refresh);self.poll.start()
        for c in (self.width_input,self.height_input,self.radius,self.kernel,self.low,self.high):c.valueChanged.connect(self.schedule)
        self.normalize.toggled.connect(self.schedule);self.stage.currentIndexChanged.connect(self.changed)
        self.generate_button.clicked.connect(self.generate);self.cancel.clicked.connect(self.cancel_job)
        self.keep.clicked.connect(self.accept);self.revert.clicked.connect(self.reject)

    @staticmethod
    def number(low,high,value,decimals=2):
        c=QDoubleSpinBox();c.setDecimals(decimals);c.setRange(low,high);c.setValue(value);return c

    def settings(self):
        return GraphSettings((self.width_input.value(),self.height_input.value()),radius=self.radius.value(),
            kernel_width=self.kernel.value(),low_threshold=self.low.value(),high_threshold=self.high.value(),
            contrast_normalized=self.normalize.isChecked())

    def begin(self):
        self.preview.makeCurrent()
        try:
            owner=self.preview.renderer.pixel_graphs
            if not self.session:
                self.opening=owner.checkpoint(self.node_id);self.opening_settings=self.settings();self.session=True
        finally:self.preview.doneCurrent()
        self.show();self.raise_();self.activateWindow()
        self.keep.setEnabled(self.accepted is not None)
        if self.accepted is None or self.stale:self.schedule()

    def schedule(self,*_):
        if self.session and self.window.source:
            self.keep.setEnabled(False);self.coalesce.start(0)

    def upstream_changed(self):
        if self.accepted:
            nodes=tuple(n for n in self.window.transform_stack.nodes if n.enabled)
            values=tuple((type(n),tuple(uniforms(n).items())) for n in nodes)
            self.stale=self.accepted.input_key[3]!=values
            if self.stale:self.status.setText('Stack changed. Generate Edges again to update this drawing.')
        self.schedule();self.changed.emit()

    def generate(self):
        if not self.window.source:return
        try:
            self.job=self.preview.request_pixel_graph(self.node_id,self.window.transform_stack.nodes,self.settings())
            self.request_error='';self.keep.setEnabled(False)
        except Exception as exc:
            self.cancel_job();self.request_error=str(exc);self.status.setText(str(exc))
        self.changed.emit()

    def refresh(self):
        if self.request_error:self.status.setText(self.request_error);return
        if not self.job:return
        self.cancel.setEnabled(self.job.status=='pending')
        self.progress.setValue(round(self.job.progress*100))
        if self.job.status=='ready':
            self.keep.setEnabled(True)
            if self.accepted is not self.job.result:self.accepted=self.job.result;self.stale=False;self.changed.emit()
            s=self.accepted.statistics
            self.status.setText('Stack changed. Generate Edges again to update this drawing.' if self.stale else
                f"{s['active_pixels']:,} pixels · {s['nodes']:,} nodes · {s['chains']:,} chains")
        elif self.job.status=='pending':
            label='Draft · previous drawing displayed' if self.accepted else (
                'Draft raster preview' if self.job.raster_job.status=='ready' else 'Generating edges')
            self.status.setText(label+'\n'+self.job.stage_name)
        elif self.job.status=='failed':self.status.setText(self.job.error);self.keep.setEnabled(self.accepted is not None)
        else:self.status.setText('Draft cancelled. Previous result retained.');self.keep.setEnabled(self.accepted is not None)
        self.changed.emit()

    def view(self):
        result=self.accepted if self.accepted and self.accepted.valid else None
        stage=self.stage.currentData()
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
        self.preview.makeCurrent()
        try:self._release_opening()
        finally:self.preview.doneCurrent()
        super().accept()

    def reject(self):
        self.cancel_job()
        self.preview.makeCurrent()
        try:
            if self.session:
                self.accepted=self.preview.renderer.pixel_graphs.restore(self.node_id,self.opening)
                settings=self.opening_settings
                for c,value in ((self.width_input,settings.size[0]),(self.height_input,settings.size[1]),
                    (self.radius,settings.radius),(self.kernel,settings.kernel_width),
                    (self.low,settings.low_threshold),(self.high,settings.high_threshold)):
                    with QSignalBlocker(c):c.setValue(value)
                with QSignalBlocker(self.normalize):self.normalize.setChecked(settings.contrast_normalized)
                self.job=None;self._release_opening()
        finally:self.preview.doneCurrent()
        if self.accepted:
            s=self.accepted.statistics
            self.status.setText(f"{s['active_pixels']:,} pixels · {s['nodes']:,} nodes · {s['chains']:,} chains")
            self.upstream_changed()
        else:self.status.setText('Generate Edges to review pixels and chains.')
        self.changed.emit();super().reject()

    def source_changed(self):
        self.cancel_job()
        self.preview.makeCurrent()
        try:
            if self.opening:self.opening.release();self.opening=None
        finally:self.preview.doneCurrent()
        self.accepted=self.job=None;self.session=False;self.request_error='';self.hide();self.changed.emit()
        self.progress.setValue(0);self.status.setText('Generate Edges to review pixels and chains.');self.stale=False

    def shutdown(self):
        self.coalesce.stop();self.poll.stop()
