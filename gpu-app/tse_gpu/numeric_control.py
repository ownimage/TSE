"""A scalar parameter with interchangeable number and slider editors."""
from pathlib import Path
from PySide6.QtCore import Qt, Signal, QSignalBlocker, QSize
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (QDoubleSpinBox, QSpinBox, QHBoxLayout, QLabel, QSlider,
    QToolButton, QWidget)


class NumericControl(QWidget):
    valueChanged = Signal(float)
    SCALE = 1000

    def __init__(self, name, suffix='', minimum=0., maximum=1., *, decimals=3):
        super().__init__()
        self.decimals = decimals
        self.SCALE = 10 ** decimals
        self.spinner = QSpinBox() if decimals == 0 else QDoubleSpinBox()
        if decimals:self.spinner.setDecimals(decimals)
        self.spinner.setRange(minimum, maximum)
        self.spinner.setSingleStep(1 if decimals == 0 else .01)
        self.spinner.setSuffix(suffix)
        self.spinner.setAccessibleName(name)
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setSingleStep(max(1, round(.01*self.SCALE)))
        self.slider.setPageStep(max(1, round(.1*self.SCALE)))
        self.slider.setAccessibleName(name)
        self.readout = QLabel()
        self.slider_page = QWidget()
        slider_layout = QHBoxLayout(self.slider_page)
        slider_layout.setContentsMargins(0, 0, 0, 0)
        slider_layout.addWidget(self.slider, 1)
        slider_layout.addWidget(self.readout)
        self.mode_button = QToolButton()
        self.mode_button.setCheckable(True)
        self.mode_button.setToolButtonStyle(Qt.ToolButtonIconOnly)
        self.mode_button.setIconSize(QSize(16, 16))
        self.mode_button.setFixedSize(24, 24)
        self.mode_button.setStyleSheet('''
            QToolButton { padding: 2px; background: #eef1f4;
                border: 1px solid #8c9da9; border-radius: 3px; }
            QToolButton:hover { background: white; }
            QToolButton:pressed { background: #c5e4f6; }
        ''')
        # Original Java artwork, bundled locally to keep this app independent.
        icons = Path(__file__).with_name('icons')
        self.editor_icons = {name: QIcon(str(icons / (name+'.png')))
            for name in ('slider', 'spinner')}
        self.mode_button.setAccessibleName(f'Switch editor for {name}')
        self.mode_button.toggled.connect(self.show_slider)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.spinner, 1)
        layout.addWidget(self.slider_page, 1)
        layout.addWidget(self.mode_button)
        self.spinner.valueChanged.connect(self.number_changed)
        self.slider.valueChanged.connect(lambda ticks: self.spinner.setValue(
            ticks if self.decimals == 0 else ticks / self.SCALE))
        self.sync_slider()
        self.show_slider(False)

    def show_slider(self, enabled):
        self.spinner.setVisible(not enabled)
        self.slider_page.setVisible(enabled)
        self.mode_button.setIcon(self.editor_icons['spinner' if enabled else 'slider'])
        self.mode_button.setToolTip('Switch to number spinner' if enabled else 'Switch to slider')

    def sync_slider(self):
        with QSignalBlocker(self.slider):
            self.slider.setRange(round(self.spinner.minimum() * self.SCALE),
                                 round(self.spinner.maximum() * self.SCALE))
            self.slider.setValue(round(self.value() * self.SCALE))
        value = f'{self.value():.{self.decimals}f}'
        text = value+self.spinner.suffix()
        self.readout.setText(value)
        self.slider.setToolTip(text)
        self.readout.setToolTip(text)

    def number_changed(self, value):
        self.sync_slider()
        self.valueChanged.emit(value)

    def value(self):
        return self.spinner.value()

    def setValue(self, value):
        self.spinner.setValue(value)

    def setRange(self, minimum, maximum):
        self.spinner.setRange(minimum, maximum)
        self.sync_slider()

    def setMinimum(self, minimum):
        self.setRange(minimum, self.spinner.maximum())

    def setMaximum(self, maximum):
        self.setRange(self.spinner.minimum(), maximum)
