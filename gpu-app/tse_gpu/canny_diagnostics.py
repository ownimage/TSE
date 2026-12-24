"""Internal raster Canny workbench: python -m tse_gpu.canny_diagnostics [image]."""
from pathlib import Path
import sys
from PIL import Image,ImageOps
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (QApplication,QMainWindow,QWidget,QVBoxLayout,QHBoxLayout,
    QFormLayout,QPushButton,QComboBox,QDoubleSpinBox,QSpinBox,QCheckBox,QLabel,QFileDialog,QProgressBar)
from .app import Preview,configure_opengl
from .raster_canny import CannySettings


class CannyDiagnostics(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle('Canny raster diagnostics');self.resize(1000,760)
        root=QWidget();self.setCentralWidget(root);layout=QHBoxLayout(root)
        controls=QVBoxLayout();layout.addLayout(controls)
        self.preview=Preview();self.preview.overlay.hide();layout.addWidget(self.preview,1)
        open_button=QPushButton('Open image');open_button.clicked.connect(self.open_image);controls.addWidget(open_button)
        form=QFormLayout();controls.addLayout(form)
        self.width_input=QSpinBox();self.height_input=QSpinBox()
        for control in (self.width_input,self.height_input):control.setRange(1,32768);control.setValue(512)
        form.addRow('Working width',self.width_input);form.addRow('Working height',self.height_input)
        self.radius=self.number(.1001,10,5.61,4);form.addRow('Gaussian radius',self.radius)
        self.kernel=QSpinBox();self.kernel.setRange(2,15);self.kernel.setValue(13);form.addRow('Kernel width',self.kernel)
        self.low=self.number(0,100,1);self.high=self.number(0,100,1)
        form.addRow('Low threshold',self.low);form.addRow('High threshold',self.high)
        self.normalize=QCheckBox();form.addRow('Normalize contrast',self.normalize)
        self.stage=QComboBox();self.stage.addItems(['input','luminance','normalized_luminance','convolution_x','convolution_y',
            'gradient_x','gradient_y','gradient','magnitude','classification','edges','histogram','contrast_table']);self.stage.setCurrentText('edges')
        form.addRow('Stage',self.stage)
        self.region=[]
        for label,value in [('View left',0),('View top',0),('View right',1),('View bottom',1)]:
            control=self.number(0,1,value,3);form.addRow(label,control);self.region.append(control)
            control.valueChanged.connect(self.show_stage)
        warning=QLabel('View bounds crop the full-grid result.\nDetection, histogram and connectivity always\nuse the full working grid. No crop-only detector.');controls.addWidget(warning)
        self.progress=QProgressBar();controls.addWidget(self.progress)
        self.status=QLabel('Open an image. OpenGL 4.3 hardware is required.');self.status.setWordWrap(True);controls.addWidget(self.status)
        self.cancel=QPushButton('Cancel draft');self.cancel.clicked.connect(self.cancel_job);controls.addWidget(self.cancel);controls.addStretch()
        self.cancel.setEnabled(False)
        self.job,self.accepted,self.source=None,None,None
        self.request_error=''
        self.coalesce=QTimer(self);self.coalesce.setSingleShot(True);self.coalesce.timeout.connect(self.generate)
        for control in (self.width_input,self.height_input,self.radius,self.kernel,self.low,self.high):control.valueChanged.connect(self.schedule)
        self.normalize.toggled.connect(self.schedule);self.stage.currentTextChanged.connect(self.show_stage)
        self.preview.failed.connect(self.status.setText);self.preview.neighborhood_failed.connect(self.status.setText)
        self.poll=QTimer(self);self.poll.setInterval(30);self.poll.timeout.connect(self.refresh);self.poll.start()

    @staticmethod
    def number(low,high,value,decimals=2):
        control=QDoubleSpinBox();control.setDecimals(decimals);control.setRange(low,high);control.setValue(value);return control

    def open_image(self):
        path,_=QFileDialog.getOpenFileName(self,'Open image','','Images (*.png *.jpg *.jpeg *.tif *.tiff *.bmp *.webp)')
        if path:self.load_path(path)

    def load_path(self,path):
        try:
            with Image.open(path) as source:image=ImageOps.exif_transpose(source).convert('RGBA')
            self.preview.load_image(image.size,image.tobytes())
            self.source=Path(path);self.accepted=None;self.preview.canny_diagnostic=None
            self.schedule()
        except Exception as exc:self.request_error=str(exc);self.status.setText(str(exc))

    def schedule(self,*_):
        if self.source:self.coalesce.start(0)

    def generate(self):
        try:
            settings=CannySettings((self.width_input.value(),self.height_input.value()),radius=self.radius.value(),
                kernel_width=self.kernel.value(),contrast_normalized=self.normalize.isChecked(),
                low_threshold=self.low.value(),high_threshold=self.high.value())
            self.job=self.preview.request_neighborhood('raster-diagnostic',(),settings)
            self.request_error=''
        except Exception as exc:
            # A failed latest control request must not leave an earlier draft
            # running and publishing settings the workbench no longer displays.
            if self.job and self.job.status in ('pending','waiting'):
                self.preview.cancel_neighborhood(self.job)
            self.cancel.setEnabled(False)
            self.request_error=str(exc);self.status.setText(str(exc))

    def refresh(self):
        if self.request_error:self.status.setText(self.request_error);return
        if not self.job:return
        self.cancel.setEnabled(self.job.status in ('pending','waiting'))
        self.progress.setValue(round(self.job.progress*100))
        if self.job.status=='ready':
            if self.accepted is not self.job.result:self.accepted=self.job.result;self.show_stage()
            self.status.setText(f'Complete · {self.job.rounds} connectivity rounds · full working grid')
        elif self.job.status=='failed':self.status.setText(self.job.error)
        elif self.job.status=='cancelled':self.status.setText('Draft cancelled; previous accepted result retained.')
        else:self.status.setText(f'Draft: {self.job.stage_name} · previous result remains displayed')

    def show_stage(self,*_):
        if not self.accepted or not self.accepted.valid:return
        region=tuple(c.value() for c in self.region)
        if region[0]>=region[2] or region[1]>=region[3]:return
        self.preview.canny_diagnostic=self.accepted,self.stage.currentText(),region;self.preview.update()

    def cancel_job(self):
        self.coalesce.stop()
        if self.job:self.preview.cancel_neighborhood(self.job)

    def closeEvent(self,event):
        self.coalesce.stop();self.poll.stop();self.preview.cleanup();super().closeEvent(event)


def main():
    configure_opengl();app=QApplication(sys.argv);app.setStyle('Fusion')
    window=CannyDiagnostics();window.show()
    if len(sys.argv)>1:QTimer.singleShot(100,lambda:window.load_path(sys.argv[1]))
    sys.exit(app.exec())


if __name__=='__main__':main()
