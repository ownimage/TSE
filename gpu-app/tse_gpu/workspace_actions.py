"""Main-window file menus, recent images, properties and transform documents."""
from pathlib import Path
import json
import os

from PySide6.QtGui import QAction, QColor
from PySide6.QtWidgets import QFileDialog, QMessageBox, QDialog

from .preferences import Properties, PropertiesDialog, write_json
from .transforms import CannyEdge
from .transform_file import read_stack, save_stack


class WorkspaceActions:
    def init_workspace(self, settings_dir):
        self.settings_dir = Path(settings_dir) if settings_dir is not None else Path(__file__).resolve().parents[1] / '.user-settings'
        self.default_properties_path = self.settings_dir / 'default.tseproperties'
        self.properties = Properties()
        self.settings_warning = ''
        if self.default_properties_path.is_file():
            try:
                self.properties = Properties.load(self.default_properties_path)
            except Exception as exc:
                self.settings_warning = f'Could not load default properties: {exc}'
        self.base_properties = self.properties
        self.properties_path = None
        self.transform_path = None
        self.image_save_path = None
        self.graph_review_id = None
        self.recent_files = []
        recent_path = self.settings_dir / 'recent.json'
        if recent_path.is_file():
            try:
                if recent_path.stat().st_size > 65536:
                    raise ValueError('Recent-file list is too large.')
                values = json.loads(recent_path.read_text(encoding='utf-8'))
                if not isinstance(values, list) or any(not isinstance(v, str) for v in values):
                    raise ValueError('Invalid recent-file list.')
                self.recent_files = list(dict.fromkeys(values))[:20]
            except Exception as exc:
                self.settings_warning = f'Could not load recent files: {exc}'

    def menu_action(self, menu, title, callback, shortcut=None):
        action = QAction(title, self)
        if shortcut:
            action.setShortcut(shortcut)
        action.triggered.connect(lambda checked=False: callback())
        menu.addAction(action)
        return action

    def create_workspace_menus(self):
        self.file_menu = self.menuBar().addMenu('File')
        self.menu_action(self.file_menu, 'Open…', self.open_image, 'Ctrl+O')
        self.save_image_action = self.menu_action(self.file_menu, 'Save', lambda: self.save_image(False), 'Ctrl+S')
        self.save_image_as_action = self.menu_action(self.file_menu, 'Save As…', self.save_image, 'Ctrl+Shift+S')
        self.recent_menu = self.file_menu.addMenu('Recent files')
        self.refresh_recent_menu()
        self.file_menu.addSeparator()
        self.menu_action(self.file_menu, 'Exit', self.close)

        self.transform_menu = self.menuBar().addMenu('Transform')
        self.menu_action(self.transform_menu, 'Open…', self.open_transforms)
        self.menu_action(self.transform_menu, 'Save', self.save_transforms)
        self.menu_action(self.transform_menu, 'Save As…', lambda: self.save_transforms(True))

        self.properties_menu = self.menuBar().addMenu('Properties')
        self.menu_action(self.properties_menu, 'Edit…', self.edit_properties)
        self.properties_menu.addSeparator()
        self.menu_action(self.properties_menu, 'Open…', self.open_properties)
        self.menu_action(self.properties_menu, 'Save', self.save_properties)
        self.menu_action(self.properties_menu, 'Save As…', lambda: self.save_properties(True))
        self.properties_menu.addSeparator()
        self.menu_action(self.properties_menu, 'Save Default', lambda: self.save_properties(path=self.default_properties_path))
        self.menu_action(self.properties_menu, 'Load Default', self.load_default_properties)
        self.menu_action(self.properties_menu, 'Reset to System Default', lambda: self.apply_properties(Properties()))
        self.save_image_action.setEnabled(False)
        self.save_image_as_action.setEnabled(False)

    def refresh_recent_menu(self):
        self.recent_menu.clear()
        for path in self.recent_files:
            action = self.menu_action(self.recent_menu, Path(path).name, lambda path=path: self.load_path(path))
            action.setToolTip(path)
            action.setStatusTip(path)
            # Full paths distinguish identical names in different directories.
            action.setText(path.replace('&', '&&'))
        if self.recent_files:
            self.recent_menu.addSeparator()
            self.menu_action(self.recent_menu, 'Clear recent files', self.clear_recent_files)
        else:
            self.recent_menu.addAction('No recent files').setEnabled(False)

    def store_recent_files(self):
        try:
            write_json(self.settings_dir / 'recent.json', self.recent_files)
        except OSError as exc:
            self.statusBar().showMessage(f'Could not save recent files: {exc}')
        self.refresh_recent_menu()

    def remember_image(self, path):
        path = str(Path(path).resolve())
        key = path.casefold() if os.name == 'nt' else path
        self.recent_files = [path] + [p for p in self.recent_files if
            (p.casefold() if os.name == 'nt' else p) != key]
        self.recent_files = self.recent_files[:20]
        self.store_recent_files()

    def clear_recent_files(self):
        self.recent_files = []
        self.store_recent_files()

    def apply_properties(self, value, base=True):
        self.properties = value
        if base:
            self.base_properties = value
        self.set_output_size((value.width, value.height))
        self.dpi.setValue(value.dpi)
        self.samples.setValue(value.samples)
        palette = tuple(QColor.fromRgbF(*getattr(value, name)).name(QColor.HexArgb)
            for name in ('colour1', 'colour2', 'colour3'))
        for canvas in (self.preview.before_overlay, self.preview.overlay):
            canvas.COLORS = palette
            canvas.update()

    def properties_for_image(self, path):
        value = self.base_properties
        if value.use_directory_properties:
            for candidate in (path.parent / 'default.tseproperties', path.with_suffix('.tseproperties')):
                if candidate.is_file():
                    value = Properties.load(candidate)
        return value

    def edit_properties(self, section=0):
        dialog = PropertiesDialog(self.properties, section, self)
        if dialog.exec() == QDialog.Accepted:
            self.apply_properties(dialog.value())

    def open_properties(self):
        path, _ = QFileDialog.getOpenFileName(self, 'Open properties', '', 'GPU Properties (*.tseproperties)')
        if not path:
            return
        try:
            value = Properties.load(path)
            self.apply_properties(value)
            self.properties_path = Path(path)
        except Exception as exc:
            QMessageBox.critical(self, 'Could not open properties', str(exc))

    def save_properties(self, save_as=False, path=None):
        if path is None:
            path = None if save_as else self.properties_path
            if path is None:
                suggestion = self.source.with_suffix('.tseproperties') if self.source else self.default_properties_path
                path, _ = QFileDialog.getSaveFileName(self, 'Save properties', str(suggestion), 'GPU Properties (*.tseproperties)')
                if not path:
                    return
                path = Path(path)
                if path.suffix.lower() != '.tseproperties':
                    path = path.with_name(path.name + '.tseproperties')
        try:
            self.properties.save(path)
            self.properties_path = Path(path)
            if Path(path).resolve() == self.default_properties_path.resolve():
                self.base_properties = self.properties
            self.statusBar().showMessage(f'Saved properties · {path}')
        except Exception as exc:
            QMessageBox.critical(self, 'Could not save properties', str(exc))

    def load_default_properties(self):
        try:
            self.apply_properties(Properties.load(self.default_properties_path) if self.default_properties_path.is_file() else Properties())
            self.properties_path = self.default_properties_path
        except Exception as exc:
            QMessageBox.critical(self, 'Could not load default properties', str(exc))

    def output_state(self):
        return {'width': self.width_input.value(), 'height': self.height_input.value(),
            'dpi': self.dpi.value(), 'samples': self.samples.value()}

    def replace_stack(self, package, before_publish=None):
        """Stage every GPU asset before publishing a replacement stack."""
        from .drawing_file import upload_drawing
        if self.drawing_editor:
            raise ValueError('Apply or cancel drawing edits before opening transforms.')
        nodes, output, drawings = package
        maximum = self.transform_stack.max_canny_nodes
        if maximum is not None and sum(isinstance(n, CannyEdge) for n in nodes) > maximum:
            raise ValueError(f'This GPU supports at most {maximum} Canny nodes in one stack.')
        renderer = self.preview.renderer
        def publish():
            staged, committed = [], []
            try:
                if renderer:
                    renderer._prepare_stack(nodes)
                for node in nodes:
                    if isinstance(node, CannyEdge) and node.drawing_id in drawings:
                        _, result = upload_drawing(renderer, drawings[node.drawing_id])
                        staged.append((node, result))
                for node, result in staged:
                    renderer.commit_canny(node, result)
                    committed.append(node.drawing_id)
                if self.preview.generation_scene:
                    self.preview.generation_scene.reject()
                if before_publish:
                    before_publish()
            except Exception:
                for uid in committed:
                    renderer.remove_canny(uid)
                raise
            finally:
                for _, result in staged:
                    result.release()
            self.graph_review_id = None
            self.transform_stack.nodes = nodes
            self.transform_stack.refresh_list(0 if nodes else -1)
            self.transform_stack.changed.emit(nodes)
        if renderer:
            self.preview.in_context(publish)
        elif drawings:
            raise ValueError('The GPU must be ready to load Canny drawings.')
        else:
            publish()
        self.set_output_size((output['width'], output['height']))
        self.dpi.setValue(output['dpi'])
        self.samples.setValue(output['samples'])

    def open_transforms(self):
        if self.drawing_editor:
            QMessageBox.information(self, 'Drawing editor open', 'Apply or cancel drawing edits before opening transforms.')
            return
        path, _ = QFileDialog.getOpenFileName(self, 'Open transforms', '', 'GPU Transforms (*.tsetransform)')
        if not path:
            return
        try:
            self.load_transform_path(path)
        except Exception as exc:
            QMessageBox.critical(self, 'Could not open transforms', str(exc))

    def load_transform_path(self, path):
        self.replace_stack(read_stack(path))
        self.transform_path = Path(path)
        self.statusBar().showMessage(f'Opened transforms · {path}')

    def save_transforms(self, save_as=False):
        if self.drawing_editor:
            QMessageBox.information(self, 'Drawing editor open', 'Apply or cancel drawing edits before saving transforms.')
            return
        path = None if save_as else self.transform_path
        if path is None:
            suggestion = self.source.with_suffix('.tsetransform') if self.source else Path('transforms.tsetransform')
            path, _ = QFileDialog.getSaveFileName(self, 'Save transforms', str(suggestion), 'GPU Transforms (*.tsetransform)')
            if not path:
                return
            path = Path(path)
            if path.suffix.lower() != '.tsetransform':
                path = path.with_name(path.name + '.tsetransform')
        try:
            self.preview.in_context(lambda: save_stack(path, self.transform_stack.nodes,
                self.output_state(), self.preview.renderer))
            self.transform_path = Path(path)
            self.statusBar().showMessage(f'Saved transforms · {path}')
        except Exception as exc:
            QMessageBox.critical(self, 'Could not save transforms', str(exc))
