"""Node-local drawing tools on the existing Qt/GL preview."""
from dataclasses import replace
from types import SimpleNamespace
import json,math,struct
from PySide6.QtCore import Qt,QTimer,QPointF,QSignalBlocker
from PySide6.QtGui import QPainter,QPen,QColor,QKeySequence,QShortcut
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QFormLayout,QHBoxLayout,QPushButton,QComboBox,
    QSpinBox,QDoubleSpinBox,QCheckBox,QLabel,QWidget,QScrollArea,QApplication,QPlainTextEdit,QFileDialog)
from .color_control import ColorControl
from .editor_versions import EditorAsset

TOOLS=(('Pixels on','on'),('Pixels off','off'),('Toggle pixels','toggle'),('Line from previous click','line'),
       ('Delete touched chains','delete'),('Keep only chosen chain','keep'),('Paint chain color','color'),
       ('Reset chain color','reset_color'),('Assign thickness','thickness'),('Reset thickness from length','reset_thickness'),
       ('Map thickness classes','remap'),('Add vertex (Shift removes)','vertex'),('Pick chain','pick'))


class EditorCanvas(QWidget):
    def __init__(self,dialog):
        super().__init__(dialog.preview);self.dialog=dialog;self.setMouseTracking(True);self.setFocusPolicy(Qt.StrongFocus)
        self.setAttribute(Qt.WA_NoSystemBackground);self.cursor_point=None;self.active=False;self.pan=None;self.space=False
        self.points=[];self.live=False;self.setAccessibleName('Canny pixel and chain editing canvas')
        self.setGeometry(dialog.preview.rect());self.show();self.raise_()
    def native(self,p):
        rect=self.dialog.preview.overlay.image_rect;r=self.dialog.region;size=self.dialog.session.workspace.size
        x=r[0]+(p.x()-rect.left())/max(1,rect.width())*(r[2]-r[0]);y=r[1]+(p.y()-rect.top())/max(1,rect.height())*(r[3]-r[1])
        return (x*size[0],(1-y)*size[1])
    def paintEvent(self,event):
        if self.cursor_point is None:return
        p=QPainter(self);p.setRenderHint(QPainter.Antialiasing);p.setPen(QPen(QColor('#e23ba8'),1.4))
        rect=self.dialog.preview.overlay.image_rect;w,h=self.dialog.session.workspace.size;r=self.dialog.region
        radius=self.dialog.radius();rx=radius*rect.width()/w/(r[2]-r[0]);ry=radius*rect.height()/h/(r[3]-r[1])
        p.drawEllipse(self.cursor_point,rx,ry);p.end()
    def mousePressEvent(self,event):
        self.setFocus();self.cursor_point=event.position()
        if event.button()==Qt.MiddleButton or (event.button()==Qt.LeftButton and self.space):
            self.pan=(event.position(),self.dialog.region);return
        if event.button()!=Qt.LeftButton:return
        if not self.dialog.preview.overlay.image_rect.contains(event.position()):return
        s=self.dialog.session
        if not s.ready:return
        point=self.native(event.position());tool=self.dialog.tool.currentData()
        if tool in ('vertex','keep','pick'):
            self.dialog.pick(point,(tool,bool(event.modifiers()&Qt.ShiftModifier)));return
        if tool=='line':
            if self.dialog.previous_point is None:self.dialog.previous_point=point;self.dialog.status.setText('Line anchor set. Click its other end.');return
            self.points=[self.dialog.previous_point,point];self.dialog.previous_point=point
            self.dialog.queue_stroke(self.points,('on','off','toggle')[self.dialog.line_operation.currentIndex()]);return
        self.active=True;self.points=[point];self.live=False
        if tool in ('on','off','toggle') and not s.busy:
            self.dialog.gl(lambda:s.begin_stroke(('on','off','toggle').index(tool),self.dialog.radius(),point));self.live=True
        event.accept();self.update()
    def mouseMoveEvent(self,event):
        self.cursor_point=event.position()
        if self.pan:
            start,r=self.pan;rect=self.dialog.preview.overlay.image_rect
            dx=(event.position().x()-start.x())/max(1,rect.width())*(r[2]-r[0]);dy=(event.position().y()-start.y())/max(1,rect.height())*(r[3]-r[1])
            self.dialog.set_region((r[0]-dx,r[1]-dy,r[2]-dx,r[3]-dy));return
        point=self.native(event.position())
        if self.active:
            self.points.append(point)
            if self.live:self.dialog.session.move_stroke(point)
        else:self.dialog.hover=point
        self.update()
    def mouseReleaseEvent(self,event):
        if self.pan:self.pan=None;return
        if event.button()==Qt.LeftButton and self.active:
            self.active=False
            if self.live:self.dialog.session.end_stroke();self.dialog.preview.update()
            else:self.dialog.queue_stroke(self.points,self.dialog.tool.currentData())
            self.points=[];self.live=False
    def wheelEvent(self,event):
        if self.active:return
        rect=self.dialog.preview.overlay.image_rect;r=self.dialog.region
        fx=(event.position().x()-rect.left())/max(1,rect.width());fy=(event.position().y()-rect.top())/max(1,rect.height())
        zoom=min(128,max(1,self.dialog.zoom*math.pow(1.25,event.angleDelta().y()/120)))
        x=r[0]+fx*(r[2]-r[0]);y=r[1]+fy*(r[3]-r[1]);d=1/zoom
        self.dialog.zoom=zoom;self.dialog.set_region((x-fx*d,y-fy*d,x+(1-fx)*d,y+(1-fy)*d))
    def keyPressEvent(self,event):
        if event.key()==Qt.Key_Space:self.space=True;return
        if event.key()==Qt.Key_Escape and self.active:
            if self.live:self.dialog.session.end_stroke(cancel=True)
            self.active=False;self.points=[];self.live=False;self.update();self.dialog.preview.update();return
        if event.matches(QKeySequence.Undo):self.dialog.undo();return
        # Keep the advertised Ctrl+Y shortcut on Linux as well as its native
        # Ctrl+Shift+Z binding returned by QKeySequence.Redo.
        if event.matches(QKeySequence.Redo) or (event.key()==Qt.Key_Y and event.modifiers()==Qt.ControlModifier):self.dialog.redo();return
        super().keyPressEvent(event)
    def keyReleaseEvent(self,event):
        if event.key()==Qt.Key_Space:self.space=False


class DrawingEditor(QDialog):
    def __init__(self,window,drawing_id):
        super().__init__(window,Qt.Tool);self.window,self.preview,self.drawing_id=window,window.preview,drawing_id
        self.setWindowTitle('Canny Edge · Edit drawing');self.resize(350,780)
        self.region=(0.,0.,1.,1.);self.zoom=1.;self.previous_point=None;self.hover=None;self.queue=[];self.current_pick=None
        self.gl(lambda:setattr(self,'session',self.preview.renderer.editors.open(window.canny_node(drawing_id),self.preview.renderer.canny_result(window.canny_node(drawing_id)))))
        root=QVBoxLayout(self);scroll=QScrollArea();scroll.setWidgetResizable(True);panel=QWidget();scroll.setWidget(panel);root.addWidget(scroll)
        form=QFormLayout(panel)
        self.tool=QComboBox()
        for text,value in TOOLS:self.tool.addItem(text,value)
        self.diameter=QSpinBox();self.diameter.setRange(1,50);self.diameter.setValue(1)
        self.line_operation=QComboBox();self.line_operation.addItems(('On','Off','Toggle'))
        form.addRow('Tool',self.tool);form.addRow('Brush diameter',self.diameter);form.addRow('Line operation',self.line_operation)
        self.color=ColorControl('Brush chain color');self.color.setValue((0.,0.,0.,1.));form.addRow('Chain color',self.color)
        self.thickness=QComboBox();self.thickness.addItems(('From length','Hidden','Thin','Medium','Thick'));form.addRow('Thickness',self.thickness)
        self.whole=QCheckBox('Apply style tool to whole drawing');form.addRow(self.whole)
        self.remap=[]
        for i,name in enumerate(('Hidden →','Thin →','Medium →','Thick →')):
            combo=QComboBox();combo.addItems(('From length','Hidden','Thin','Medium','Thick'));combo.setCurrentIndex(i+1)
            form.addRow(name,combo);self.remap.append(combo)
        self.candidates=QComboBox();form.addRow('Chain at cursor',self.candidates);self.candidates.currentIndexChanged.connect(self.choose_chain)
        self.copy=QPushButton('Copy selected chain diagnostics');form.addRow(self.copy);self.copy.clicked.connect(self.copy_chain)
        self.checks={}
        for key,title,value in (('curves','Styled curves',True),('edges','Authored pixels',True),('nodes','Nodes',True),
                ('vertices','Fitting vertices',True),('segments','Segment centerlines',False),('controls','Control polygons',False),('grid','Pixel grid',True)):
            c=QCheckBox(title);c.setChecked(value);c.toggled.connect(self.preview.update);self.checks[key]=c;form.addRow(c)
        self.auto=QCheckBox('Update curves after each gesture');self.auto.setChecked(True);form.addRow(self.auto);self.auto.toggled.connect(lambda value:setattr(self.session,'auto_update',value))
        self.tolerance=QDoubleSpinBox();self.tolerance.setRange(.1,10);self.tolerance.setDecimals(2);self.tolerance.setValue(self.session.node.generation.line_tolerance)
        self.preference=QDoubleSpinBox();self.preference.setRange(.1,100);self.preference.setDecimals(2);self.preference.setValue(self.session.node.generation.curve_preference)
        form.addRow('Line tolerance (pixels)',self.tolerance);form.addRow('Curve preference',self.preference)
        self.tolerance.editingFinished.connect(self.fit_settings);self.preference.editingFinished.connect(self.fit_settings)
        self.refit=QPushButton('Update curves / Refit drawing');form.addRow(self.refit);self.refit.clicked.connect(lambda:self.gl(self.session.refit))
        self.resolve=QPushButton('Use global styles for conflicting chains');form.addRow(self.resolve);self.resolve.clicked.connect(self.resolve_conflicts)
        self.home=QPushButton('Fit view');form.addRow(self.home);self.home.clicked.connect(self.fit_view)
        note=QLabel('Wheel: zoom · Middle drag or Space+drag: pan\nEscape cancels a gesture. Shift+vertex click removes a vertex. Choose a chain explicitly at junctions.');note.setWordWrap(True);form.addRow(note)
        self.status=QLabel('Opening GPU drawing…');self.status.setWordWrap(True);root.addWidget(self.status)
        row=QHBoxLayout();root.addLayout(row);self.undo_button=QPushButton('Undo');self.redo_button=QPushButton('Redo')
        row.addWidget(self.undo_button);row.addWidget(self.redo_button);self.undo_button.clicked.connect(self.undo);self.redo_button.clicked.connect(self.redo)
        row=QHBoxLayout();root.addLayout(row);self.apply=QPushButton('Apply');self.cancel=QPushButton('Cancel')
        row.addWidget(self.apply);row.addWidget(self.cancel);self.apply.clicked.connect(self.accept);self.cancel.clicked.connect(self.reject)
        self.canvas=EditorCanvas(self);self.preview.editor_scene=self
        self.timer=QTimer(self);self.timer.setInterval(30);self.timer.timeout.connect(self.refresh);self.timer.start()
        self.show();self.move(window.x()+8,window.y()+45);self.preview.update()
    def gl(self,action):
        try:return self.preview.in_context(action)
        except Exception as exc:
            if hasattr(self,'status'):self.status.setText(str(exc))
            else:raise
    def radius(self):return .5 if self.tool.currentData() in ('toggle','vertex') else self.diameter.value()/2
    def fit_settings(self):
        self.gl(lambda:self.session.fit_settings(line_tolerance=self.tolerance.value(),curve_preference=self.preference.value()))
    def options(self):return {key:c.isChecked() for key,c in self.checks.items()}
    def set_region(self,r):
        width=r[2]-r[0];height=r[3]-r[1];x=min(1-width,max(0,r[0]));y=min(1-height,max(0,r[1]));self.region=(x,y,x+width,y+height)
        self.preview.update();self.canvas.update()
    def fit_view(self):self.zoom=1.;self.set_region((0.,0.,1.,1.))
    def queue_stroke(self,points,tool):
        if len(self.queue)>=64:self.status.setText('Stroke queue is full. Wait for updates.');return
        self.queue.append((tuple(points),tool,self.radius(),self.color.value(),self.thickness.currentIndex(),tuple(c.currentIndex() for c in self.remap),self.whole.isChecked()))
    def pick(self,point,action=None):
        self.hover=None
        def done(result):
            previous=self.session.selected
            self.current_pick=result
            with QSignalBlocker(self.candidates):
                self.candidates.clear();self.candidates.addItem('Choose chain…',None)
                for chain in result.chains:self.candidates.addItem(str(chain),chain)
                if len(result.chains)==1:self.candidates.setCurrentIndex(1)
                elif previous and previous.component==result.component and previous.chain in result.chains:self.candidates.setCurrentIndex(self.candidates.findData(previous.chain))
            self.choose_chain()
            if action:
                tool,remove=action;selection=self.session.selected
                if selection is None:self.status.setText('Choose a chain at this junction, then click again.');return
                if tool=='vertex':self.gl(lambda:self.session.vertex(selection,point,remove))
                elif tool=='keep':self.gl(lambda:self.session.chain_command([],self.radius(),'keep',chosen=selection))
        self.gl(lambda:self.session.pick(point,done))
    def choose_chain(self):
        chain=self.candidates.currentData();pick=self.current_pick
        self.session.selected=SimpleNamespace(component=pick.component,chain=chain,native=pick.native) if pick and chain is not None else None
        self.preview.update()
    def refresh(self):
        s=self.session;self.canvas.setGeometry(self.preview.rect())
        if not s.busy and self.queue:
            points,tool,radius,color,kind,remap,whole=self.queue.pop(0)
            def command():
                if tool in ('on','off','toggle'):
                    s.begin_stroke(('on','off','toggle').index(tool),radius,points[0])
                    for p in points[1:]:s.move_stroke(p)
                    s.end_stroke()
                else:
                    commands=list(zip(points,points[1:])) or [(points[0],points[0])]
                    if tool=='delete':s.chain_command(commands,radius,'delete')
                    else:s.chain_command(commands,radius,'style',operation={'color':0,'reset_color':1,'thickness':2,'reset_thickness':3,'remap':4}[tool],color=color,assignment=kind,remap=remap,whole=whole)
            self.gl(command)
        if self.hover and not s.busy and not self.queue:
            point=self.hover;self.hover=None;self.pick(point)
        conflicts=sum(c.conflicts for c in s.version.components.values()) if s.version else 0
        self.apply.setEnabled(bool(s.ready and not s.busy and not s.dirty and not conflicts and not self.queue))
        self.undo_button.setEnabled(not s.busy and s.position>0);self.redo_button.setEnabled(not s.busy and s.position<len(s.history))
        self.resolve.setEnabled(not s.busy and conflicts>0);self.refit.setEnabled(not s.busy and s.dirty)
        self.copy.setEnabled(bool(s.selected and not s.busy and not s.dirty))
        self.tolerance.setEnabled(not s.busy and not s.dirty);self.preference.setEnabled(not s.busy and not s.dirty)
        if not s.busy:
            with QSignalBlocker(self.tolerance):self.tolerance.setValue(s.node.generation.line_tolerance)
            with QSignalBlocker(self.preference):self.preference.setValue(s.node.generation.curve_preference)
        if s.error:self.status.setText(s.error)
        elif s.busy:self.status.setText(s.owner.current.stage_name)
        elif s.dirty:self.status.setText('Pixels changed. Update curves before Apply or chain editing.')
        elif s.version:self.status.setText(f'{s.version.chains:,} chains · {s.version.segments:,} segments\nUndo {s.position}/{len(s.history)} · deltas {s.history_bytes/1024:.1f} KiB · arena {s.owner.arena.used/1048576:.2f} MiB'+(f'\n{s.history_trimmed} older undo entries released at the history limit.' if s.history_trimmed else '')+(f'\n{conflicts} style conflicts need resolution.' if conflicts else ''))
        self.preview.update()
    def undo(self):self.gl(lambda:self.session.restore(False))
    def redo(self):self.gl(lambda:self.session.restore(True))
    def resolve_conflicts(self):
        self.gl(lambda:self.session.chain_command([],1.,'style',operation=5,whole=True))
    def copy_chain(self):
        s=self.session;selected=s.selected
        if not selected or s.busy:return
        def read():
            comp=s.version.components[selected.component];bank=comp.bank;buffer=s.owner.arena.buffer
            h=struct.unpack('8I',buffer.read(size=32,offset=16*(bank.chunks['paths'].start+2*selected.chain)))
            r=struct.unpack('4I',buffer.read(size=16,offset=16*(bank.chunks['fit_chains'].start+selected.chain)))
            pixels=struct.unpack(f'{h[1]}I',buffer.read(size=4*h[1],offset=16*bank.chunks['path_pixels'].start+4*h[0]))
            raw=buffer.read(size=96*r[3],offset=16*bank.chunks['fit_segments'].start+96*r[2]) if r[3] else b''
            payload=dict(format='tse-canny-chain-v1',working_size=s.workspace.size,component=selected.component,pixels_native=pixels,
                segment_record_layout='4 uint32 IDs, 16 float32 geometry/metrics, 4 uint32 flags; height-normalized Y-up',segments=[struct.unpack_from('4I16f4I',raw,96*i) for i in range(r[3])])
            text=json.dumps(payload,separators=(',',':'));self.diagnostic_payload=text
            QApplication.clipboard().setText(text)
            if QApplication.clipboard().text()!=text:
                dialog=QDialog(self);dialog.setWindowTitle('Selected chain diagnostics');dialog.resize(600,360)
                layout=QVBoxLayout(dialog);layout.addWidget(QLabel('The system clipboard is unavailable. Select the text or save the diagnostic payload.'))
                view=QPlainTextEdit(text);view.setReadOnly(True);layout.addWidget(view)
                save=QPushButton('Save JSON…');layout.addWidget(save)
                def save_json():
                    path,_=QFileDialog.getSaveFileName(dialog,'Save selected chain diagnostics','chain.json','JSON (*.json)')
                    if path:
                        from pathlib import Path
                        Path(path).write_text(text,encoding='utf-8')
                save.clicked.connect(save_json);dialog.show();self.diagnostic_dialog=dialog
        self.gl(read)
    def accept(self):
        if not self.apply.isEnabled():return
        def commit(asset):
            try:
                self.window.commit_drawing(self.drawing_id,asset,generation=self.session.node.generation,chain_styles=(),use_authored_styles=True)
            finally:asset.release()
            self.finish();super(DrawingEditor,self).accept()
        self.gl(lambda:self.session.make_asset(commit))
    def finish(self):
        self.timer.stop();self.preview.editor_scene=None;self.canvas.hide();self.canvas.deleteLater()
        self.gl(self.preview.renderer.editors.close);self.window.drawing_editor=None
        self.window.transform_stack.setEnabled(True)
        self.window.update_comparison(cancel=True)
    def reject(self):self.finish();super().reject()
