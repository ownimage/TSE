"""Ordered transform controls. Editing state does not touch GL resources."""
from dataclasses import replace

from PySide6.QtCore import Qt, Signal, QSignalBlocker
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFormLayout, QGroupBox,
    QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton,
    QVBoxLayout, QWidget)

from .numeric_control import NumericControl
from .color_control import ColorControl
from .transforms import (TRANSFORM_TYPES, PARAMETERS, Crop, Wrap, Border, Rotate,
                        VariableStretch3, LayerCake, RuleOfThirds, CannyEdge)


class TransformStack(QGroupBox):
    changed = Signal(object)
    selectionChanged = Signal(int)
    generateRequested = Signal(str)
    reviewRequested = Signal(str)
    keepDrawingRequested = Signal(str)
    discardDrawingRequested = Signal(str)

    def __init__(self):
        super().__init__('2 · Transform stack')
        self.nodes = (Wrap(),)
        self.max_canny_nodes=None
        layout = QVBoxLayout(self)
        picker = QHBoxLayout()
        self.type_picker = QComboBox()
        self.type_picker.setAccessibleName('Transform to add')
        for kind in sorted(TRANSFORM_TYPES, key=lambda kind: kind.title.casefold()):
            self.type_picker.addItem(kind.title, kind)
        self.add_button = QPushButton('Add')
        self.add_button.clicked.connect(self.add_transform)
        picker.addWidget(self.type_picker, 1)
        picker.addWidget(self.add_button)
        layout.addLayout(picker)
        layout.addWidget(QLabel('Source → top to bottom → output'))
        layout.addWidget(QLabel('Check a row to use that transform.'))
        self.list = QListWidget()
        self.list.setAccessibleName('Transform stack')
        self.list.setFixedHeight(110)
        self.list.currentRowChanged.connect(self.select_transform)
        self.list.currentRowChanged.connect(self.selectionChanged)
        self.list.itemChanged.connect(self.change_use)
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
        self.fields = {}
        self.editor_pages = [empty]
        for kind in TRANSFORM_TYPES:
            page = QWidget()
            form = QFormLayout(page)
            form.setContentsMargins(0, 0, 0, 0)
            form.setRowWrapPolicy(QFormLayout.WrapLongRows)
            if kind in (VariableStretch3,LayerCake,RuleOfThirds):
                hint = 'Heights: 0 at the bottom, 1 at the top.'
            elif kind is Rotate:
                hint = 'Positive turns rotate the image clockwise.'
            elif kind is CannyEdge:
                hint = 'Generate edges and review fitted lines and curves.'
            else:
                hint = 'Top-left image coordinates: (0, 0) to (1, 1).'
            title = QLabel(kind.title + '\n' + hint)
            title.setWordWrap(True)
            form.addRow(title)
            self.fields[kind] = {}
            for name, spec in PARAMETERS[kind].items():
                label = f'{kind.title} {spec.label}'
                if spec.kind == 'number':
                    field = NumericControl(label, minimum=spec.minimum, maximum=spec.maximum)
                    signal = field.valueChanged
                elif spec.kind == 'bool':
                    field = QCheckBox(spec.label)
                    signal = field.toggled
                elif spec.kind == 'color':
                    field = ColorControl(label)
                    signal = field.valueChanged
                else:
                    field = QComboBox()
                    field.addItems(spec.choices)
                    signal = field.currentIndexChanged
                field.setAccessibleName(label)
                signal.connect(lambda value, name=name: self.change_parameter(name, value))
                self.fields[kind][name] = field
                form.addRow('' if spec.kind == 'bool' else spec.label, field)
            if kind is CannyEdge:
                self.canny_status=QLabel('Open an image, then Generate Edges.');self.canny_status.setWordWrap(True)
                form.insertRow(1,self.canny_status)
                for attr,label,signal in (
                    ('canny_generate_button','Generate Edges…',self.generateRequested),
                    ('canny_review_button','Review pixels, chains and curves',self.reviewRequested),
                    ('canny_keep_button','Keep current drawing',self.keepDrawingRequested),
                    ('canny_discard_button','Discard drawing',self.discardDrawingRequested)):
                    button=QPushButton(label);setattr(self,attr,button)
                    button.clicked.connect(lambda checked=False,signal=signal:self.canny_action(signal))
                    if attr=='canny_generate_button':form.insertRow(2,button)
                    elif attr=='canny_review_button':form.insertRow(3,button)
                    else:form.addRow(button)
            self.editor_pages.append(page)
            editor_layout.addWidget(page)
        # Stable handles for the original controls and their smoke checks.
        self.offset = self.fields[Wrap]['offset']
        self.crop_fields = self.fields[Crop]
        layout.addWidget(self.editors)
        self.validation_message = QLabel()
        self.validation_message.setWordWrap(True)
        layout.addWidget(self.validation_message)
        self.reset_button = QPushButton('Reset selected transform')
        self.reset_button.clicked.connect(self.reset_transform)
        layout.addWidget(self.reset_button)
        self.refresh_list(0)

    def selected_canny(self):
        row=self.list.currentRow()
        return self.nodes[row] if 0<=row<len(self.nodes) and isinstance(self.nodes[row],CannyEdge) else None

    def canny_action(self,signal):
        node=self.selected_canny()
        if node:signal.emit(node.drawing_id)

    def update_canny(self,drawing_id,**changes):
        for row,node in enumerate(self.nodes):
            if isinstance(node,CannyEdge) and node.drawing_id==drawing_id:
                self.nodes=self.nodes[:row]+(replace(node,**changes),)+self.nodes[row+1:]
                self.update_row(row)
                if self.list.currentRow()==row:self.select_transform(row)
                self.changed.emit(self.nodes);return

    def canny_available(self,available,maximum=None):
        self.max_canny_nodes=maximum
        index=self.type_picker.findData(CannyEdge)
        self.type_picker.model().item(index).setEnabled(available)
        self.type_picker.setItemData(index,'' if available else 'Canny Edge requires desktop OpenGL 4.3.',Qt.ToolTipRole)

    def refresh_list(self, selected):
        self.list.blockSignals(True)
        self.list.clear()
        for index, node in enumerate(self.nodes):
            self.list.addItem(QListWidgetItem())
            self.update_row(index)
        self.list.setCurrentRow(selected)
        self.list.blockSignals(False)
        self.select_transform(selected)
        self.selectionChanged.emit(selected)

    def update_row(self, row):
        node = self.nodes[row]
        with QSignalBlocker(self.list):
            item = self.list.item(row)
            item.setText(f'{row + 1} · {node.title}' + ('' if node.enabled else ' (off)'))
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if node.enabled else Qt.Unchecked)
            item.setToolTip('Use this transform. Uncheck to bypass it and keep its settings.')

    def change_use(self, item):
        row = self.list.row(item)
        if not 0 <= row < len(self.nodes):
            return
        enabled = item.checkState() == Qt.Checked
        if self.nodes[row].enabled == enabled:
            return
        node = replace(self.nodes[row], enabled=enabled)
        self.nodes = self.nodes[:row] + (node,) + self.nodes[row+1:]
        self.update_row(row)
        self.changed.emit(self.nodes)

    def select_transform(self, row, clear_message=True):
        if clear_message:
            self.validation_message.clear()
        selected = 0 <= row < len(self.nodes)
        self.up_button.setEnabled(selected and row > 0)
        self.down_button.setEnabled(selected and row < len(self.nodes) - 1)
        self.remove_button.setEnabled(selected)
        self.reset_button.setEnabled(selected)
        if not selected:
            self.show_editor(0)
            return
        node = self.nodes[row]
        kind = type(node)
        self.reset_button.setToolTip('Reset pixel style; keep the drawing and generation settings.' if kind is CannyEdge else 'Reset this transform’s parameters.')
        self.show_editor(TRANSFORM_TYPES.index(kind) + 1)
        controls = self.fields[kind]
        # Block every field before adjusting any limits; a different selected
        # node's old values must never be clamped back into document state.
        for field in controls.values():
            field.blockSignals(True)
        for name, spec in PARAMETERS[kind].items():
            field, value = controls[name], getattr(node, name)
            if spec.kind == 'number':
                field.setRange(spec.minimum, spec.maximum)
                field.setValue(value)
            elif spec.kind == 'bool':
                field.setChecked(value)
            elif spec.kind == 'choice':
                field.setCurrentIndex(value)
            else:
                field.setValue(value)
        if isinstance(node, (Crop, Border)):
            controls['left'].setMaximum(min(PARAMETERS[kind]['left'].maximum, node.right - .001))
            controls['right'].setMinimum(max(PARAMETERS[kind]['right'].minimum, node.left + .001))
            controls['top'].setMaximum(min(PARAMETERS[kind]['top'].maximum, node.bottom - .001))
            controls['bottom'].setMinimum(max(PARAMETERS[kind]['bottom'].minimum, node.top + .001))
        if isinstance(node, VariableStretch3):
            controls['lowest'].setMaximum(node.highest - .001)
            controls['highest'].setMinimum(node.lowest + .001)
            controls['low'].setMaximum(node.high - .001)
            controls['high'].setMinimum(node.low + .001)
        if isinstance(node, Rotate):
            controls['turns'].setEnabled(node.preset == 0)
            controls['extend'].setEnabled(node.point)
        for field in controls.values():
            field.blockSignals(False)

    def show_editor(self, selected):
        for index, page in enumerate(self.editor_pages):
            page.setVisible(index == selected)

    def add_transform(self):
        kind = self.type_picker.currentData()
        if kind is CannyEdge and self.max_canny_nodes is not None and sum(isinstance(n,CannyEdge) for n in self.nodes)>=self.max_canny_nodes:
            self.validation_message.setText(f'This GPU supports at most {self.max_canny_nodes} Canny nodes in one stack.');return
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
        self.update_row(row)
        self.select_transform(row)
        self.changed.emit(self.nodes)

    def change_parameter(self, name, value):
        self.edit_selected({name:value})

    def edit_selected(self, changes):
        row = self.list.currentRow()
        if 0 <= row < len(self.nodes):
            try:
                node = replace(self.nodes[row], **changes)
            except ValueError as exc:
                self.validation_message.setText(str(exc))
                self.select_transform(row, clear_message=False)
                return
            self.validation_message.clear()
            self.replace_selected(node)

    def reset_transform(self):
        row = self.list.currentRow()
        if 0 <= row < len(self.nodes):
            node = self.nodes[row]
            self.replace_selected(CannyEdge(enabled=node.enabled,drawing_id=node.drawing_id,generation=node.generation)
                                  if isinstance(node,CannyEdge) else type(node)(enabled=node.enabled))
