"""Generation and exact draft rollback owned by one Canny transform."""
from dataclasses import replace
from PySide6.QtCore import QTimer,Signal,QSignalBlocker,Qt,QEvent,QRectF
from PySide6.QtGui import QOpenGLContext,QPainter,QPen,QColor
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QFormLayout,QHBoxLayout,QPushButton,QComboBox,
    QCheckBox,QLabel,QProgressBar,QScrollArea,QWidget,QGroupBox)
from .numeric_control import NumericControl


class PreviewWindowOverlay(QWidget):
    """Vector outline only; the full input image remains visible underneath."""
    def __init__(self,preview):
        super().__init__(preview)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.image_rect=QRectF();self.selection_rect=QRectF()
        self.hide()

    def set_rects(self,image,selection):
        self.setGeometry(self.parentWidget().rect())
        self.image_rect,self.selection_rect=image,selection
        self.raise_();self.update()

    def paintEvent(self,event):
        painter=QPainter(self);painter.setClipRect(self.image_rect)
        painter.setBrush(Qt.NoBrush)
        rect=self.selection_rect.adjusted(.5,.5,-.5,-.5)
        for color,width in (('#101820',3),('#55dcff',1)):
            pen=QPen(QColor(color));pen.setWidth(width);pen.setCosmetic(True)
            painter.setPen(pen);painter.drawRect(rect)


def tuning_window(size, origin, extent, margin):
    """Integer working-grid crop plus the detector's finite neighborhood halo."""
    w,h=size;vw,vh=(min(w,extent[0]),min(h,extent[1]))
    x,y=(min(max(0,origin[0]),w-vw),min(max(0,origin[1]),h-vh))
    visible=(x,y,x+vw,y+vh)
    bounds=(max(0,x-margin),max(0,y-margin),min(w,x+vw+margin),min(h,y+vh+margin))
    return visible,bounds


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
        super().__init__(window.preview,Qt.Widget)
        self.setWindowFlags(Qt.Widget)
        self.node_id=node_id
        self.window,self.preview=window,window.preview
        self.setWindowTitle('Canny Edge · Generate and fit');self.setFixedWidth(332)
        self.phase='raster';self.raw_result=None;self.raw_bounds=None;self.raw_visible=None
        self.view_rects=();self.extent=(1,1);self.drag=None
        self.selection_overlay=PreviewWindowOverlay(self.preview)
        self.destroyed.connect(self.selection_overlay.deleteLater)
        self.preview.installEventFilter(self)
        root=QVBoxLayout(self)
        scroll=QScrollArea();self.scroll=scroll;scroll.setWidgetResizable(True);panel=QWidget();scroll.setWidget(panel)
        root.addWidget(scroll);layout=QVBoxLayout(panel)
        self.note=QLabel();self.note.setWordWrap(True);layout.addWidget(self.note)
        form=QFormLayout();form.setRowWrapPolicy(QFormLayout.WrapLongRows);layout.addLayout(form)
        self.width_input=self.number(1,32768,512,0,'Working width');self.height_input=self.number(1,32768,512,0,'Working height')
        form.addRow('Working width',self.width_input);form.addRow('Working height',self.height_input)
        self.radius=self.number(.1001,10,5.61,4,'Gaussian radius');self.kernel=self.number(2,15,13,0,'Kernel width')
        self.low=self.number(0,100,1,2,'Low threshold');self.high=self.number(0,100,1,2,'High threshold')
        form.addRow('Gaussian radius',self.radius);form.addRow('Kernel width',self.kernel)
        form.addRow('Low threshold',self.low);form.addRow('High threshold',self.high)
        self.normalize=QCheckBox();form.addRow('Normalize contrast',self.normalize)
        self.native=QPushButton('Use source dimensions');form.addRow(self.native)
        self.native.clicked.connect(self.source_dimensions)
        self.crop_group=QGroupBox('Raw preview window');crop=QFormLayout(self.crop_group);crop.setRowWrapPolicy(QFormLayout.WrapLongRows);layout.addWidget(self.crop_group)
        self.preview_limit=self.number(64,1024,512,0,'Maximum preview side')
        crop.addRow('Maximum preview side',self.preview_limit)
        self.x_input=self.number(0,32767,0,0,'Preview X');self.y_input=self.number(0,32767,0,0,'Preview Y')
        for c in (self.x_input,self.y_input):c.valueChanged.connect(self.schedule)
        crop.addRow('Preview X',self.x_input);crop.addRow('Preview Y',self.y_input)
        self.fill_preview=QCheckBox('Fill output preview');crop.addRow(self.fill_preview)
        self.fill_preview.setToolTip('Enlarge the existing preview pixels to fill the output area. Detection resolution stays the same.')
        self.fill_preview.toggled.connect(self.changed)
        self.crop_label=QLabel();self.crop_label.setWordWrap(True);crop.addRow(self.crop_label)
        note=QLabel('Move the outline over the full input to choose a preview window; click elsewhere to center it there. Drag the output to pan too. Output is 1:1 unless Fill output preview is on. Only the window plus a Gaussian margin is detected; crop contrast and connectivity can differ from the full image.');note.setWordWrap(True);crop.addRow(note)
        self.preview_limit.valueChanged.connect(self.schedule)
        self.fit_group=QGroupBox('Mapping and fitting');form=QFormLayout(self.fit_group);form.setRowWrapPolicy(QFormLayout.WrapLongRows);layout.addWidget(self.fit_group)
        self.tolerance=self.number(.1,10,1.2,3,'Line tolerance');self.preference=self.number(.1,100,1.2,3,'Curve preference')
        form.addRow('Line Tolerance (pixels)',self.tolerance);form.addRow('Curve Preference',self.preference)
        self.stage=QComboBox()
        for title,value in STAGES:self.stage.addItem(title,value)
        form.addRow('Review stage',self.stage)
        self.region=[]
        for label,value in (('View left',0),('View top',0),('View right',1),('View bottom',1)):
            c=self.number(0,1,value,3,label);form.addRow(label,c);self.region.append(c);c.valueChanged.connect(self.changed)
        note=QLabel('These review bounds crop the completed full working map.');note.setWordWrap(True);form.addRow(note)
        legend=QLabel('Fits: straight amber · quadratic mint\nVertices red · control points violet\nNodes: red · loop starts cyan · branches amber');form.addRow(legend)
        layout=root
        self.progress=QProgressBar();layout.addWidget(self.progress)
        self.status=QLabel('Ready to generate.');self.status.setWordWrap(True);layout.addWidget(self.status)
        row=QHBoxLayout();layout.addLayout(row)
        self.generate_button=QPushButton('Generate');self.cancel=QPushButton('Cancel draft');self.cancel.setEnabled(False)
        row.addWidget(self.generate_button);row.addWidget(self.cancel)
        self.refit_button=QPushButton('Refit current chains');layout.addWidget(self.refit_button)
        self.continue_button=QPushButton('Continue to mapping and fitting');layout.addWidget(self.continue_button)
        self.back_button=QPushButton('Back to raw edge tuning');layout.addWidget(self.back_button)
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
        self.continue_button.clicked.connect(self.continue_mapping)
        self.back_button.clicked.connect(lambda:self.set_phase('raster',generate=True))
        self.generate_button.clicked.connect(self.generate);self.cancel.clicked.connect(self.cancel_job)
        self.keep.clicked.connect(self.accept);self.revert.clicked.connect(self.reject)
        self.set_phase('raster')

    def set_phase(self,phase,generate=False):
        self.phase=phase
        raw=phase=='raster'
        self.selection_overlay.setVisible(raw and self.session)
        self.crop_group.setVisible(raw);self.fit_group.setVisible(not raw)
        self.continue_button.setVisible(raw);self.back_button.setVisible(not raw)
        self.refit_button.setVisible(not raw);self.keep.setVisible(not raw)
        self.note.setText('1 · Tune raw Canny pixels. Continue when the edges work across the image.' if raw else
            '2 · Review full-grid cleanup, chains and fitted curves. Apply commits this drawing.')
        self.generate_button.setText('Update raw preview' if raw else 'Generate full drawing')
        self.continue_button.setEnabled(False)
        if generate:self.schedule()
        self.changed.emit()

    def source_dimensions(self):
        if self.window.source_size:
            self.width_input.setValue(self.window.source_size[0]);self.height_input.setValue(self.window.source_size[1])

    def window_bounds(self):
        return tuning_window((self.width_input.value(),self.height_input.value()),
            (self.x_input.value(),self.y_input.value()),self.extent,2*self.kernel.value()+2)

    def draw(self,target):
        """Full-domain input with an outline; the right view samples the crop."""
        areas=self.preview.image_viewports(target.size)
        width,height=target.size
        extent=(min(self.preview_limit.value(),areas[-1][2]),
            min(self.preview_limit.value(),areas[-1][3]))
        if extent!=self.extent:
            self.extent=extent
            self.schedule()
        visible,_=self.window_bounds();x,y,right,bottom=visible;vw,vh=right-x,bottom-y
        for c,value,maximum in ((self.x_input,x,self.width_input.value()-vw),(self.y_input,y,self.height_input.value()-vh)):
            with QSignalBlocker(c):c.setMaximum(maximum);c.setValue(value)
        self.crop_label.setText(f'Pixels {x}–{right-1}, {y}–{bottom-1} · {vw} × {vh} visible')
        w,h=self.width_input.value(),self.height_input.value()
        region=(x/w,y/h,right/w,bottom/h)
        self.view_rects=[]
        for i,(left,low,aw,ah) in enumerate(areas):
            viewport=(left,low,aw,ah) if i==0 or self.fill_preview.isChecked() else (left+(aw-vw)//2,low+(ah-vh)//2,vw,vh)
            pw,ph=viewport[2:]
            self.view_rects.append(QRectF(viewport[0]*self.preview.width()/width,
                (height-viewport[1]-ph)*self.preview.height()/height,pw*self.preview.width()/width,ph*self.preview.height()/height))
            if i==0:self.preview.renderer.draw(target,(pw,ph),self.prefix(),checker=True,viewport=viewport)
            elif self.raw_result and self.raw_result.valid and self.raw_visible==visible:
                bx,by,br,bb=self.raw_bounds
                crop=((x-bx)/(br-bx),(y-by)/(bb-by),(right-bx)/(br-bx),(bottom-by)/(bb-by))
                self.preview.renderer.draw_canny_stage(target,(pw,ph),self.raw_result,'edges',crop,viewport)
        if self.view_rects:
            full=self.view_rects[0]
            selection=QRectF(full.left()+region[0]*full.width(),full.top()+region[1]*full.height(),
                (region[2]-region[0])*full.width(),(region[3]-region[1])*full.height())
            self.selection_overlay.set_rects(full,selection)
            self.preview.before_overlay.set_image_rect(full);self.preview.overlay.set_image_rect(self.view_rects[-1])
        self.preview.update_overlay_masks()

    def eventFilter(self,obj,event):
        if obj is self.preview and self.session and self.phase=='raster':
            if event.type()==QEvent.MouseButtonPress and event.button() in (Qt.LeftButton,Qt.MiddleButton):
                if len(self.view_rects)!=2:return False
                full,output=self.view_rects;point=event.position()
                if full.contains(point):
                    if not self.selection_overlay.selection_rect.contains(point):
                        visible,_=self.window_bounds();vw,vh=visible[2]-visible[0],visible[3]-visible[1]
                        self.x_input.setValue(round((point.x()-full.left())/full.width()*self.width_input.value()-vw/2))
                        self.y_input.setValue(round((point.y()-full.top())/full.height()*self.height_input.value()-vh/2))
                    self.drag=('input',point,self.x_input.value(),self.y_input.value())
                elif output.contains(point):
                    self.drag=('output',point,self.x_input.value(),self.y_input.value())
                if self.drag:
                    self.preview.setCursor(Qt.ClosedHandCursor);return True
            if event.type()==QEvent.MouseMove and self.drag:
                kind,point,x,y=self.drag;full,output=self.view_rects
                if kind=='input':sx,sy=self.width_input.value()/full.width(),self.height_input.value()/full.height()
                else:
                    visible,_=self.window_bounds()
                    sx,sy=-(visible[2]-visible[0])/output.width(),-(visible[3]-visible[1])/output.height()
                self.x_input.setValue(round(x+(event.position().x()-point.x())*sx))
                self.y_input.setValue(round(y+(event.position().y()-point.y())*sy))
                return True
            if event.type()==QEvent.MouseButtonRelease and self.drag:
                self.drag=None;self.preview.unsetCursor();return True
        return super().eventFilter(obj,event)

    @staticmethod
    def number(low,high,value,decimals=2,name='Canny value'):
        c=NumericControl(name,minimum=low,maximum=high,decimals=decimals);c.setValue(value);return c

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

    def begin(self,review=False):
        if self.session:return
        current=QOpenGLContext.currentContext()==self.preview.context()
        if not current:self.preview.makeCurrent()
        try:
            if not self.session:
                node=self.node();self.accepted=self.preview.renderer.canny_result(node)
                self.job=None;self.request_error=''
                self.load_settings(node.generation)
                self.opening=self.accepted.owner.pin(self.accepted) if self.accepted else None
                self.opening_settings=node.generation;self.session=True
                self.accepted_settings=node.generation;self.requested_settings=None
                self.last_input=self.preview.renderer.canny_input(self.prefix())
                self.stale=self.preview.renderer.canny_stale(node,self.prefix())
        finally:
            if not current:self.preview.doneCurrent()
        self.job=None;self.raw_result=None;self.raw_bounds=None;self.raw_visible=None
        self.set_phase('fit' if review and self.accepted else 'raster')
        self.window.begin_canny_review(self)
        self.setFocus()
        self.keep.setEnabled(self.accepted is not None)
        if self.phase=='raster' or self.accepted is None or self.stale:self.schedule()

    def schedule(self,*_):
        if self.session and self.window.source:
            # Detector/grid edits return to the cheap raw stage. Fitting values
            # use schedule_fit below and never implicitly redetect a crop.
            if self.phase!='raster':self.set_phase('raster')
            self.keep.setEnabled(False);self.continue_button.setEnabled(False);self.coalesce.start(140)
            self.preview.update()

    def schedule_fit(self,*_):
        if self.accepted and (hasattr(self.accepted,'editor_version') or 'input' not in self.accepted.planes) and self.job is None:
            self.keep.setEnabled(False)
            self.status.setText('Refit current chains opens the authored drawing editor. Generate replaces its pixels from the image input.')
        elif self.phase=='fit' and self.session:
            self.keep.setEnabled(False);self.coalesce.start(140)

    def upstream_changed(self):
        current=self.preview.renderer.canny_input(self.prefix())
        changed=current!=self.last_input;self.last_input=current
        if self.accepted and self.accepted.valid:
            self.stale=self.preview.renderer.canny_stale(self.node(),self.prefix())
        if self.session and changed:self.schedule()
        self.changed.emit()

    def generate(self):
        if not self.window.source:return
        self.coalesce.stop()
        try:
            settings=self.settings()
            if self.job and self.job.status in ('pending','waiting'):self.preview.cancel_neighborhood(self.job)
            if self.phase=='raster':
                visible,bounds=self.window_bounds();x,y,right,bottom=bounds;w,h=settings.size
                raster=replace(settings.raster_settings(),size=(right-x,bottom-y))
                self.job=self.preview.request_neighborhood('tuning:'+self.node_id,self.prefix(),raster,
                    sample_region=(x/w,y/h,right/w,bottom/h))
                self.requested_bounds=bounds;self.requested_visible=visible
            else:self.job=self.preview.request_pixel_graph(self.node_id,self.prefix(),settings)
            self.requested_settings=settings
            self.job_phase=self.phase
            self.request_error='';self.keep.setEnabled(False)
        except Exception as exc:
            self.cancel_job();self.request_error=str(exc);self.status.setText(str(exc))
        self.changed.emit()

    def continue_mapping(self):
        if self.coalesce.isActive() or not self.job or self.job.status!='ready':return
        if self.phase!='raster':return
        self.set_phase('fit')
        self.stage.setCurrentIndex(self.stage.findData('fit_curves'))
        self.release_tuning()
        self.generate()

    def release_tuning(self):
        self.preview.in_context(lambda:self.preview.renderer.neighborhood.release_node('tuning:'+self.node_id))
        self.raw_result=None;self.raw_bounds=None;self.raw_visible=None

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
        if self.coalesce.isActive() or (self.job and self.job_phase!=self.phase):return
        self.refit_button.setEnabled(bool(self.accepted and not self.stale and
            self.accepted_settings and self.settings().raster_settings()==self.accepted_settings.raster_settings() and
            not (self.job and self.job.status=='pending')))
        if self.request_error:self.status.setText(self.request_error);return
        if not self.job:return
        self.cancel.setEnabled(self.job.status in ('pending','waiting'))
        self.progress.setValue(round(self.job.progress*100))
        if self.job.status=='ready':
            if self.phase=='raster':
                self.raw_result=self.job.result;self.raw_bounds=self.requested_bounds;self.raw_visible=self.requested_visible
                self.continue_button.setEnabled(not self.coalesce.isActive())
                self.status.setText(f'Raw Canny preview ready · {self.job.settings.size[0]} × {self.job.settings.size[1]} pixels including margin.\nTune the detector, pan to check other areas, then Continue.')
                self.changed.emit();return
            self.keep.setEnabled(True)
            self.accepted_settings=self.requested_settings
            if self.accepted is not self.job.result:self.accepted=self.job.result;self.stale=False;self.changed.emit()
            s=self.accepted.statistics
            self.status.setText('Input changed. Generate Edges again to update this drawing.' if self.stale else
                f"{s['active_pixels']:,} pixels · {s['nodes']:,} nodes · {s['chains']:,} chains\n"
                f"{s['fit_lines']:,} straight fits → {s['fit_segments']:,} segments ({s['fit_curves']:,} quadratics)\n"
                f"Maximum source-chain error: {s['fit_max_error']:.3f} pixels"+
                ('\nLegacy fallback exceeds fitting tolerance.' if s['fit_max_error']>self.accepted.settings.line_tolerance*self.accepted.settings.curve_preference+.001 else ''))
        elif self.job.status in ('pending','waiting'):
            label='Detecting raw preview' if self.phase=='raster' else ('Draft · previous drawing displayed' if self.accepted else
                ('Draft raster preview' if self.job.raster_job.status=='ready' else 'Generating edges'))
            self.status.setText(label+'\n'+self.job.stage_name)
        elif self.job.status=='failed':self.status.setText(self.job.error);self.keep.setEnabled(self.accepted is not None)
        else:self.status.setText('Draft cancelled. Previous result retained.');self.keep.setEnabled(self.accepted is not None)
        self.changed.emit()

    def view(self):
        if self.phase=='raster':return None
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
        if self.job and self.job.status in ('pending','waiting'):self.preview.cancel_neighborhood(self.job)
        self.continue_button.setEnabled(False)
        self.keep.setEnabled(self.accepted is not None)
        self.changed.emit()

    def _release_opening(self):
        if self.opening:self.opening.release();self.opening=None
        self.session=False
        self.selection_overlay.hide()

    def accept(self):
        if self.phase!='fit':return
        if self.coalesce.isActive() or (self.job and self.job.status=='pending'):return
        if not self.accepted or not self.accepted.valid:return
        current=self.preview.renderer.canny_input(self.prefix())
        existing=self.accepted is self.preview.renderer.canny_result(self.node())
        if not existing and (self.accepted.input_key[0],self.accepted.input_key[3])!=current:
            self.status.setText('Input changed. Generate Edges again before applying.');return
        settings=self.accepted_settings
        current=QOpenGLContext.currentContext()==self.preview.context()
        if not current:self.preview.makeCurrent()
        try:
            if not existing:self.window.commit_drawing(self.node_id,self.accepted,generation=settings,use_authored_styles=True)
            self.release_tuning()
            self._release_opening()
        except Exception as exc:
            self.status.setText(str(exc));return
        finally:
            if not current:self.preview.doneCurrent()
        if existing:self.window.transform_stack.update_canny(self.node_id,generation=settings)
        self.accepted=self.preview.renderer.canny_result(self.node())
        self.job=None;self.load_settings(settings)
        self.window.end_canny_review()
        self.changed.emit()
        super().accept()

    def reject(self):
        self.cancel_job()
        self.drag=None;self.preview.unsetCursor()
        current=QOpenGLContext.currentContext()==self.preview.context()
        if not current:self.preview.makeCurrent()
        try:
            if self.session:
                owner=self.preview.renderer._pixel_graphs
                if owner:owner.restore(self.node_id,self.opening)
                self.accepted=self.preview.renderer.canny_result(self.node())
                self.load_settings(self.opening_settings)
                self.job=None;self._release_opening()
            self.release_tuning()
        finally:
            if not current:self.preview.doneCurrent()
        if self.accepted:
            s=self.accepted.statistics
            self.status.setText(f"{s['active_pixels']:,} pixels · {s['nodes']:,} nodes · {s['chains']:,} chains")
            self.upstream_changed()
        else:self.status.setText('Generate Edges to review pixels and chains.')
        self.window.end_canny_review()
        self.changed.emit();super().reject()

    def source_changed(self):
        self.cancel_job()
        current=QOpenGLContext.currentContext()==self.preview.context()
        if not current:self.preview.makeCurrent()
        try:
            if self.opening:self.opening.release();self.opening=None
            self.release_tuning()
        finally:
            if not current:self.preview.doneCurrent()
        self.accepted=self.preview.renderer.canny_result(self.node());self.job=None
        self.session=False;self.request_error='';self.hide();self.changed.emit()
        self.selection_overlay.hide()
        if self.preview.generation_scene is self:self.window.end_canny_review()
        self.progress.setValue(0);self.status.setText('Input changed. Generate Edges or Keep current drawing.');self.stale=True

    def shutdown(self):
        self.coalesce.stop();self.poll.stop()
        self.selection_overlay.hide()

    def dispose(self):
        self.shutdown();self.cancel_job()
        current=QOpenGLContext.currentContext()==self.preview.context()
        if not current:self.preview.makeCurrent()
        try:
            self._release_opening();self.release_tuning();self.preview.renderer.remove_canny(self.node_id)
        finally:
            if not current:self.preview.doneCurrent()
        if self.preview.generation_scene is self:self.window.end_canny_review()
        self.accepted=self.job=None;self.hide();self.deleteLater()
