"""Ordered transform controls. Editing state does not touch GL resources."""
from dataclasses import replace

from PySide6.QtCore import Qt, Signal, QSignalBlocker
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFormLayout, QGroupBox,
    QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton,
    QVBoxLayout, QWidget, QSpinBox, QTabWidget)

from .numeric_control import NumericControl
from .color_control import ColorControl
from .transforms import (TRANSFORM_TYPES, PARAMETERS, Crop, Wrap, Border, Rotate,
                        VariableStretch3, LayerCake, RuleOfThirds, CannyEdge, ChainStyle)


class TransformStack(QGroupBox):
    changed = Signal(object)
    selectionChanged = Signal(int)
    generateRequested = Signal(str)
    reviewRequested = Signal(str)
    editRequested = Signal(str)
    keepDrawingRequested = Signal(str)
    discardDrawingRequested = Signal(str)
    chainSelectionRequested = Signal(str,int)
    saveDrawingRequested = Signal(str)
    loadDrawingRequested = Signal(str)
    duplicateRequested = Signal()

    def __init__(self):
        super().__init__('Transform stack')
        self.nodes = ()
        self.node_factory = lambda kind: kind()
        self.max_canny_nodes=None
        self.chain_context=None;self.chain_key=None
        self.chain_base=(0,None)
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
        self.list = QListWidget()
        self.list.setAccessibleName('Transform stack')
        self.list.setStyleSheet('''
            QListWidget::item { padding: 3px 0; border: 1px solid transparent; }
            QListWidget::item:selected {
                background: #245b85; color: white; border: 1px solid #72d4ff;
            }
            QListWidget::item:selected:!active {
                background: #245b85; color: white; border: 1px solid #72d4ff;
            }
        ''')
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
        self.duplicate_button=QPushButton('Duplicate selected transform')
        self.duplicate_button.clicked.connect(self.duplicateRequested)
        layout.addWidget(self.duplicate_button)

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
                hint = 'Fitted lines are sampled at final output resolution.'
            else:
                hint = 'Top-left image coordinates: (0, 0) to (1, 1).'
            title = QLabel(kind.title + '\n' + hint)
            title.setWordWrap(True)
            form.addRow(title)
            self.fields[kind] = {}
            target_forms={}
            if kind is CannyEdge:
                self.canny_tabs=QTabWidget();form.addRow(self.canny_tabs)
                for label,names in (
                    ('Lines',('long_length','thick_width','medium_length','medium_width',
                        'short_length','thin_width','equalize','show_lines','line_color','line_opacity')),
                    ('Ends',('end_shape','end_length_type','end_percent','end_pixels','end_thickness')),
                    ('Shadow',('show_shadow','shadow_x','shadow_y','shadow_width','shadow_color','shadow_opacity')),
                    ('Pixels',('show_pixels','pixel_color','white_fade','background')),
                    ('Chain',())):
                    tab=QWidget();group=QFormLayout(tab);group.setRowWrapPolicy(QFormLayout.WrapLongRows)
                    self.canny_tabs.addTab(tab,label)
                    for name in names:target_forms[name]=group
                    if label=='Lines':line_order=names
                    if label=='Ends':self.canny_ends_form=group
                    if label=='Chain':chain_tab_form=group
            parameter_names = tuple(PARAMETERS[kind])
            if kind is CannyEdge:
                parameter_names = line_order + tuple(name for name in parameter_names if name not in line_order)
            for name in parameter_names:
                spec = PARAMETERS[kind][name]
                label = f'{kind.title} {spec.label}'
                if spec.kind == 'number':
                    field = NumericControl(label, minimum=spec.minimum, maximum=spec.maximum)
                    signal = field.valueChanged
                    if kind is CannyEdge:field.mode_button.toggled.connect(self.refresh_editor_size)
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
                target_forms.get(name,form).addRow('' if spec.kind == 'bool' else spec.label, field)
            if kind is CannyEdge:
                self.canny_status=QLabel('Open an image, then Generate Edges.');self.canny_status.setWordWrap(True)
                form.insertRow(1,self.canny_status)
                for attr,label,signal in (
                    ('canny_generate_button','Generate Edges…',self.generateRequested),
                    ('canny_review_button','Review pixels, chains and curves',self.reviewRequested),
                    ('canny_edit_button','Edit pixels and chains…',self.editRequested),
                    ('canny_save_button','Save Canny Drawing…',self.saveDrawingRequested),
                    ('canny_load_button','Load Canny Drawing…',self.loadDrawingRequested),
                    ('canny_keep_button','Keep current drawing',self.keepDrawingRequested),
                    ('canny_discard_button','Discard drawing',self.discardDrawingRequested)):
                    button=QPushButton(label);setattr(self,attr,button)
                    button.clicked.connect(lambda checked=False,signal=signal:self.canny_action(signal))
                    if attr=='canny_generate_button':form.insertRow(2,button)
                    elif attr=='canny_review_button':form.insertRow(3,button)
                    elif attr=='canny_edit_button':form.insertRow(4,button)
                    else:form.addRow(button)
                self.chain_panel=QGroupBox('Selected chain style');chain_form=QFormLayout(self.chain_panel)
                self.chain_id=QSpinBox();self.chain_id.setRange(0,0)
                self.chain_class=QComboBox();self.chain_class.addItems(('From length','Hidden','Thin','Medium','Thick'))
                self.chain_use_color=QCheckBox('Override line color');self.chain_color=ColorControl('Selected chain color')
                self.chain_note=QLabel('Apply a drawing to style individual chains.');self.chain_note.setWordWrap(True)
                chain_form.addRow('Chain ID',self.chain_id);chain_form.addRow('Thickness',self.chain_class)
                chain_form.addRow(self.chain_use_color);chain_form.addRow('Color',self.chain_color);chain_form.addRow(self.chain_note)
                chain_tab_form.addRow(self.chain_panel)
                self.chain_id.valueChanged.connect(self.request_chain)
                self.chain_class.currentIndexChanged.connect(self.change_chain_style)
                self.chain_use_color.toggled.connect(self.change_chain_style)
                self.chain_color.valueChanged.connect(self.change_chain_style)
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
        self.refresh_list(-1)
        self.canny_tabs.currentChanged.connect(self.refresh_editor_size)

    def selected_canny(self):
        row=self.list.currentRow()
        return self.nodes[row] if 0<=row<len(self.nodes) and isinstance(self.nodes[row],CannyEdge) else None

    def canny_action(self,signal):
        node=self.selected_canny()
        if node:signal.emit(node.drawing_id)

    def request_chain(self,*_):
        node=self.selected_canny()
        if node:self.chainSelectionRequested.emit(node.drawing_id,self.chain_id.value())

    def chain_available(self,drawing_id,revision,count):
        context=(drawing_id,revision,count)
        changed=context!=self.chain_context;self.chain_context=context
        with QSignalBlocker(self.chain_id):self.chain_id.setRange(0,max(0,count-1))
        self.chain_panel.setEnabled(count>0)
        if changed:
            self.chain_key=None
            if count:self.request_chain()
            else:self.chain_note.setText('Apply a drawing to style individual chains.')
        else:self.refresh_chain_style()

    def set_chain_key(self,drawing_id,chain_id,key):
        node=self.selected_canny()
        if not node or node.drawing_id!=drawing_id or chain_id!=self.chain_id.value():return
        self.chain_key=key;self.refresh_chain_style()

    def refresh_chain_style(self):
        node=self.selected_canny()
        style=next((s for s in node.chain_styles if s.key==self.chain_key),None) if node else None
        for control in (self.chain_class,self.chain_use_color,self.chain_color):control.blockSignals(True)
        kind,color=(style.thickness,style.color) if style else self.chain_base if node and node.use_authored_styles else (0,None)
        self.chain_class.setCurrentIndex(kind)
        self.chain_use_color.setChecked(color is not None)
        self.chain_color.setValue(color if color is not None else (0.,0.,0.,1.))
        self.chain_color.setEnabled(self.chain_key is not None and self.chain_use_color.isChecked())
        self.chain_class.setEnabled(self.chain_key is not None);self.chain_use_color.setEnabled(self.chain_key is not None)
        self.chain_note.setText('Overrides follow this chain’s stable identity.' if self.chain_key else 'This chain slot has no retained geometry.')
        for control in (self.chain_class,self.chain_use_color,self.chain_color):control.blockSignals(False)

    def change_chain_style(self,*_):
        node=self.selected_canny()
        if not node or self.chain_key is None:return
        style=ChainStyle(self.chain_key,self.chain_class.currentIndex(),self.chain_color.value() if self.chain_use_color.isChecked() else None)
        values=tuple(s for s in node.chain_styles if s.key!=style.key)
        if style.thickness or style.color is not None or self.chain_base!=(0,None):values+=(style,)
        self.edit_selected({'chain_styles':values})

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
        self.duplicate_button.setEnabled(selected)
        self.reset_button.setEnabled(selected)
        if not selected:
            self.show_editor(0)
            return
        node = self.nodes[row]
        kind = type(node)
        self.reset_button.setToolTip('Reset drawing styles; keep the drawing and generation settings.' if kind is CannyEdge else 'Reset this transform’s parameters.')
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
        if isinstance(node,CannyEdge):
            for name in ('short_length','medium_length','long_length'):controls[name].setEnabled(node.equalize==0)
            self.canny_ends_form.setRowVisible(controls['end_percent'],node.end_length_type==0)
            self.canny_ends_form.setRowVisible(controls['end_pixels'],node.end_length_type==1)
            self.canny_tabs.updateGeometry()
            self.refresh_editor_size()
        for field in controls.values():
            field.blockSignals(False)

    def show_editor(self, selected):
        for index, page in enumerate(self.editor_pages):
            page.setVisible(index == selected)
        self.refresh_editor_size()

    def refresh_editor_size(self, *_):
        row = self.list.currentRow()
        selected = TRANSFORM_TYPES.index(type(self.nodes[row]))+1 if 0<=row<len(self.nodes) else 0
        if selected and isinstance(self.nodes[row],CannyEdge):
            tabs = self.canny_tabs
            # QTabWidget otherwise reserves room for its largest hidden page.
            chrome = tabs.sizeHint().height() - max(tabs.widget(i).sizeHint().height() for i in range(tabs.count()))
            tabs.setFixedHeight(chrome + tabs.currentWidget().sizeHint().height())
            self.editor_pages[selected].layout().activate()
        # Hidden pages must not leave the old editor's short height constraining
        # a newly selected control-heavy page inside the outer scroll area.
        self.editors.layout().invalidate()
        self.editors.setMinimumHeight(self.editor_pages[selected].minimumSizeHint().height())
        self.editors.updateGeometry()

    def add_transform(self):
        kind = self.type_picker.currentData()
        if kind is CannyEdge and self.max_canny_nodes is not None and sum(isinstance(n,CannyEdge) for n in self.nodes)>=self.max_canny_nodes:
            self.validation_message.setText(f'This GPU supports at most {self.max_canny_nodes} Canny nodes in one stack.');return
        self.nodes += (self.node_factory(kind),)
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
            if isinstance(self.nodes[row],CannyEdge) and {'short_length','medium_length','long_length'} & changes.keys():
                changes=dict(changes,equalize=0)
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
            self.replace_selected(CannyEdge(enabled=node.enabled,drawing_id=node.drawing_id,generation=node.generation,use_authored_styles=False)
                                  if isinstance(node,CannyEdge) else type(node)(enabled=node.enabled))
