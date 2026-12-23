"""Ordered transform controls. Editing state does not touch GL resources."""
from dataclasses import replace

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QComboBox, QDoubleSpinBox, QFormLayout, QGroupBox,
    QHBoxLayout, QLabel, QListWidget, QPushButton, QSlider,
    QVBoxLayout, QWidget)

from .transforms import TRANSFORM_TYPES, Crop, Wrap


class TransformStack(QGroupBox):
    changed = Signal(object)

    def __init__(self):
        super().__init__('2 · Transform stack')
        self.nodes = (Wrap(),)
        layout = QVBoxLayout(self)
        picker = QHBoxLayout()
        self.type_picker = QComboBox()
        self.type_picker.setAccessibleName('Transform to add')
        for kind in TRANSFORM_TYPES:
            self.type_picker.addItem(kind.title)
        self.add_button = QPushButton('Add')
        self.add_button.clicked.connect(self.add_transform)
        picker.addWidget(self.type_picker, 1)
        picker.addWidget(self.add_button)
        layout.addLayout(picker)
        layout.addWidget(QLabel('Source → top to bottom → output'))
        self.list = QListWidget()
        self.list.setAccessibleName('Transform stack')
        self.list.setFixedHeight(110)
        self.list.currentRowChanged.connect(self.select_transform)
        layout.addWidget(self.list)
        actions = QHBoxLayout()
        self.up_button = QPushButton('↑ Up')
        self.down_button = QPushButton('↓ Down')
        self.remove_button = QPushButton('Remove')
        self.up_button.clicked.connect(lambda: self.move_transform(-1))
        self.down_button.clicked.connect(lambda: self.move_transform(1))
        self.remove_button.clicked.connect(self.remove_transform)
        for button in (self.up_button, self.down_button, self.remove_button):
            actions.addWidget(button)
        layout.addLayout(actions)

        self.editors = QWidget()
        editor_layout = QVBoxLayout(self.editors)
        editor_layout.setContentsMargins(0, 0, 0, 0)
        empty = QLabel('No transform selected. Add one above.')
        empty.setWordWrap(True)
        editor_layout.addWidget(empty)
        wrap_page = QWidget()
        wrap_layout = QVBoxLayout(wrap_page)
        wrap_layout.setContentsMargins(0, 0, 0, 0)
        wrap_layout.addWidget(QLabel('Horizontal offset (unit square)'))
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(0, 1000)
        self.slider.setAccessibleName('Horizontal offset')
        self.offset = QDoubleSpinBox()
        self.offset.setRange(0, 1)
        self.offset.setDecimals(3)
        self.offset.setSingleStep(.01)
        self.offset.setSuffix(' turns')
        self.offset.setAccessibleName('Horizontal offset in turns')
        self.slider.valueChanged.connect(lambda value: self.offset.setValue(value / 1000))
        self.offset.valueChanged.connect(self.change_offset)
        wrap_layout.addWidget(self.slider)
        wrap_layout.addWidget(self.offset)
        editor_layout.addWidget(wrap_page)

        crop_page = QWidget()
        crop_layout = QFormLayout(crop_page)
        crop_layout.setContentsMargins(0, 0, 0, 0)
        crop_hint = QLabel('Rectangle in the input unit square. Top-left is (0, 0).')
        crop_hint.setWordWrap(True)
        crop_layout.addRow(crop_hint)
        self.crop_fields = {}
        for name in ('left', 'top', 'right', 'bottom'):
            field = QDoubleSpinBox()
            field.setDecimals(3)
            field.setSingleStep(.01)
            field.setRange(0, 1)
            field.setAccessibleName(f'Crop {name}')
            field.valueChanged.connect(lambda value, name=name: self.change_crop(name, value))
            self.crop_fields[name] = field
            crop_layout.addRow(name.capitalize(), field)
        editor_layout.addWidget(crop_page)
        self.editor_pages = (empty, wrap_page, crop_page)
        layout.addWidget(self.editors)
        self.reset_button = QPushButton('Reset selected transform')
        self.reset_button.clicked.connect(self.reset_transform)
        layout.addWidget(self.reset_button)
        self.refresh_list(0)

    def refresh_list(self, selected):
        self.list.blockSignals(True)
        self.list.clear()
        for index, node in enumerate(self.nodes):
            self.list.addItem(f'{index + 1} · {node.title}')
        self.list.setCurrentRow(selected)
        self.list.blockSignals(False)
        self.select_transform(selected)

    def select_transform(self, row):
        selected = 0 <= row < len(self.nodes)
        self.up_button.setEnabled(selected and row > 0)
        self.down_button.setEnabled(selected and row < len(self.nodes) - 1)
        self.remove_button.setEnabled(selected)
        self.reset_button.setEnabled(selected)
        if not selected:
            self.show_editor(0)
            return
        node = self.nodes[row]
        if isinstance(node, Wrap):
            self.show_editor(1)
            for field, value in ((self.offset, node.offset), (self.slider, round(node.offset * 1000))):
                field.blockSignals(True)
                field.setValue(value)
                field.blockSignals(False)
        else:
            self.show_editor(2)
            # Update all bounds with signals blocked: changing selection must
            # never edit the selected node or clamp a different node's values.
            for name, field in self.crop_fields.items():
                field.blockSignals(True)
                field.setRange(0, 1)
                field.setValue(getattr(node, name))
            self.crop_fields['left'].setMaximum(node.right - .001)
            self.crop_fields['right'].setMinimum(node.left + .001)
            self.crop_fields['top'].setMaximum(node.bottom - .001)
            self.crop_fields['bottom'].setMinimum(node.top + .001)
            for field in self.crop_fields.values():
                field.blockSignals(False)

    def show_editor(self, selected):
        for index, page in enumerate(self.editor_pages):
            page.setVisible(index == selected)

    def add_transform(self):
        kind = TRANSFORM_TYPES[self.type_picker.currentIndex()]
        self.nodes += (kind(),)
        self.refresh_list(len(self.nodes) - 1)
        self.changed.emit(self.nodes)

    def move_transform(self, step):
        row = self.list.currentRow()
        destination = row + step
        if not (0 <= row < len(self.nodes) and 0 <= destination < len(self.nodes)):
            return
        nodes = list(self.nodes)
        nodes.insert(destination, nodes.pop(row))
        self.nodes = tuple(nodes)
        self.refresh_list(destination)
        self.changed.emit(self.nodes)

    def remove_transform(self):
        row = self.list.currentRow()
        if 0 <= row < len(self.nodes):
            self.nodes = self.nodes[:row] + self.nodes[row + 1:]
            self.refresh_list(min(row, len(self.nodes) - 1))
            self.changed.emit(self.nodes)

    def replace_selected(self, node):
        row = self.list.currentRow()
        self.nodes = self.nodes[:row] + (node,) + self.nodes[row + 1:]
        self.select_transform(row)
        self.changed.emit(self.nodes)

    def change_offset(self, value):
        row = self.list.currentRow()
        if 0 <= row < len(self.nodes) and isinstance(self.nodes[row], Wrap):
            self.replace_selected(replace(self.nodes[row], offset=value))

    def change_crop(self, name, value):
        row = self.list.currentRow()
        if 0 <= row < len(self.nodes) and isinstance(self.nodes[row], Crop):
            self.replace_selected(replace(self.nodes[row], **{name: value}))

    def reset_transform(self):
        row = self.list.currentRow()
        if 0 <= row < len(self.nodes):
            self.replace_selected(type(self.nodes[row])())
