"""RGBA color picker; color state never depends on GL resources."""
from PySide6.QtCore import Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QColorDialog, QPushButton


class ColorControl(QPushButton):
    valueChanged = Signal(object)

    def __init__(self, name):
        super().__init__()
        self.setAccessibleName(name)
        self._value = (1., 1., 1., 1.)
        self.setValue(self._value)
        self.clicked.connect(self.choose)

    def value(self):
        return self._value

    def setValue(self, value):
        changed = self._value != value
        self._value = value
        color = QColor.fromRgbF(*value)
        self.setText(f'{color.name()} · alpha {value[3]:.3f}')
        self.setToolTip('Choose color and opacity')
        if changed:
            self.valueChanged.emit(value)

    def choose(self):
        color = QColorDialog.getColor(QColor.fromRgbF(*self._value), self, 'Choose color',
                                      QColorDialog.ShowAlphaChannel)
        if color.isValid():
            self.setValue(color.getRgbF())
