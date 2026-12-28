"""Application properties and their transactional, sectioned editor."""
from dataclasses import asdict, dataclass, replace
from pathlib import Path
import json
import os
import tempfile

from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFormLayout,
    QLabel, QSpinBox, QTabWidget, QVBoxLayout, QWidget)

from .color_control import ColorControl
from .transforms import CannyEdge, Rotate, Polar, SquarePolar


def write_json(path, value):
    """Replace only after a complete write, in the destination directory."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=path.parent, suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(value, stream, indent=2, allow_nan=False)
            stream.write('\n')
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


@dataclass(frozen=True)
class Properties:
    use_directory_properties: bool = True
    auto_load_transforms: bool = True
    width: int = 1024
    height: int = 1024
    dpi: int = 300
    samples: int = 2
    colour1: tuple = (.33, .86, 1., 1.)
    colour2: tuple = (1., .79, .40, 1.)
    colour3: tuple = (.86, .57, 1., 1.)
    out_of_bounds: tuple = (1., 1., 1., 1.)
    foreground: tuple = (0., 0., 0., 1.)
    background: tuple = (1., 1., 1., 1.)
    canny_size: int = 512
    line_tolerance: float = 1.2
    curve_preference: float = 1.2

    def __post_init__(self):
        import math
        for name in ('use_directory_properties', 'auto_load_transforms'):
            if type(getattr(self, name)) is not bool:
                raise ValueError(f'{name} must be a boolean.')
        for name, low, high in (('width', 1, 100000), ('height', 1, 100000),
                ('dpi', 30, 1000), ('samples', 1, 8), ('canny_size', 1, 32768)):
            value = getattr(self, name)
            if type(value) is not int or not low <= value <= high:
                raise ValueError(f'{name} must be an integer from {low} to {high}.')
        for name, low, high in (('line_tolerance', .1, 10), ('curve_preference', .1, 100)):
            value = getattr(self, name)
            if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
                raise ValueError(f'Invalid {name}.')
        for name in COLOURS:
            value = getattr(self, name)
            if not isinstance(value, (list, tuple)) or len(value) != 4 or any(
                    type(v) not in (int, float) or not math.isfinite(v) or not 0 <= v <= 1 for v in value):
                raise ValueError(f'Invalid {name} RGBA colour.')
            object.__setattr__(self, name, tuple(value))

    def node(self, kind):
        if kind is CannyEdge:
            from .pixel_graph import GraphSettings
            return CannyEdge(generation=GraphSettings((self.canny_size, self.canny_size),
                line_tolerance=self.line_tolerance, curve_preference=self.curve_preference),
                line_color=self.foreground, pixel_color=self.foreground, background=self.background)
        if kind in (Rotate, Polar, SquarePolar):
            return kind(color=self.out_of_bounds)
        return kind()

    def save(self, path):
        write_json(path, {'format': 'tse-properties', 'version': 1, 'values': asdict(self)})

    @classmethod
    def load(cls, path):
        path = Path(path)
        if path.stat().st_size > 65536:
            raise ValueError('Properties file is too large.')
        data = json.loads(path.read_text(encoding='utf-8'))
        if data.get('format') != 'tse-properties' or data.get('version') != 1:
            raise ValueError('Unsupported GPU properties file.')
        return cls(**data['values'])


COLOURS = {'colour1': 'Control colour 1', 'colour2': 'Control colour 2',
    'colour3': 'Control colour 3', 'out_of_bounds': 'Out of bounds',
    'foreground': 'Canny foreground', 'background': 'Canny background'}


class PropertiesDialog(QDialog):
    SECTIONS = ('Defaults', 'Sizes', 'Colours', 'Transforms')

    def __init__(self, properties, section=0, parent=None):
        super().__init__(parent)
        from .numeric_control import NumericControl
        self.setWindowTitle('Properties')
        self.resize(480, 390)
        self.original = properties
        self.fields = {}
        root = QVBoxLayout(self)
        self.tabs = QTabWidget()
        root.addWidget(self.tabs)
        forms = []
        for title in self.SECTIONS:
            page = QWidget()
            forms.append(QFormLayout(page))
            self.tabs.addTab(page, title)
        for name, label in (('use_directory_properties', 'Use directory default properties'),
                            ('auto_load_transforms', 'Automatically load image transform file')):
            field = QCheckBox(label)
            field.setChecked(getattr(properties, name))
            self.fields[name] = field
            forms[0].addRow(field)
        note = QLabel('On opening an image, load default.tseproperties from its folder, '
            'then the image’s .tsetransform file when enabled. Otherwise start with an empty stack.')
        note.setWordWrap(True)
        forms[0].addRow(note)
        for name, label, low, high in (('width', 'Default output width', 1, 100000),
                ('height', 'Default output height', 1, 100000), ('dpi', 'DPI', 30, 1000),
                ('samples', 'Samples per axis', 1, 8), ('canny_size', 'Canny working size', 1, 32768)):
            field = QSpinBox()
            field.setRange(low, high)
            field.setValue(getattr(properties, name))
            self.fields[name] = field
            forms[3 if name == 'canny_size' else 1].addRow(label, field)
        for name, label in COLOURS.items():
            field = ColorControl(label)
            field.setValue(getattr(properties, name))
            self.fields[name] = field
            forms[2].addRow(label, field)
        for name, label, high in (('line_tolerance', 'Canny line tolerance', 10),
                                  ('curve_preference', 'Canny curve preference', 100)):
            field = NumericControl(label, minimum=.1, maximum=high)
            field.setValue(getattr(properties, name))
            self.fields[name] = field
            forms[3].addRow(label, field)
        note = QLabel('Colour and transform defaults apply to newly added nodes. '
                      'Existing drawings and transform values keep their settings.')
        note.setWordWrap(True)
        forms[3].addRow(note)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)
        self.tabs.setCurrentIndex(section)

    def value(self):
        return replace(self.original, **{name: field.isChecked() if isinstance(field, QCheckBox)
            else field.value() for name, field in self.fields.items()})
