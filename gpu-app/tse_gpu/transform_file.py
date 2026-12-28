"""Portable GPU transform stacks, including accepted standalone Canny drawings."""
from dataclasses import asdict, fields
from pathlib import Path
from uuid import uuid4
import json
import os
import tempfile
import zipfile

from .transforms import TRANSFORM_TYPES, PARAMETERS, CannyEdge
from .preferences import Properties

MAX_BYTES = 260 * 1024 * 1024
MAX_MANIFEST = 4 * 1024 * 1024
MAX_NODES = 128


def decode_node(kind, values):
    kinds = {kind.__name__: kind for kind in TRANSFORM_TYPES}
    if kind not in kinds or not isinstance(values, dict):
        raise ValueError('Unknown transform type or invalid parameters.')
    cls = kinds[kind]
    if set(values) != {f.name for f in fields(cls)} - {'drawing_id'}:
        raise ValueError(f'Invalid {kind} parameter names.')
    for name, spec in PARAMETERS[cls].items():
        if spec.kind == 'number' and type(values[name]) not in (int, float):
            raise ValueError(f'Invalid numeric parameter {name}.')
    if cls is CannyEdge:
        from .drawing_file import _node
        return _node(values, uuid4().hex)
    return cls(**values)


def validate_output(output):
    if not isinstance(output, dict) or set(output) != {'width', 'height', 'dpi', 'samples'}:
        raise ValueError('Invalid transform output settings.')
    Properties(**output)
    return output


def save_stack(path, nodes, output, renderer=None):
    from .drawing_file import save_drawing
    validate_output(output)
    if len(nodes) > MAX_NODES:
        raise ValueError('Too many transforms to save.')
    path = Path(path)
    manifest = {'format': 'tse-transform-stack', 'version': 1, 'output': output, 'nodes': []}
    # Staging in the same directory also makes the final replace atomic.
    with tempfile.TemporaryDirectory(dir=path.parent) as directory:
        temporary = Path(directory) / 'stack.tmp'
        with zipfile.ZipFile(temporary, 'w', compression=zipfile.ZIP_STORED) as archive:
            total = 0
            for index, node in enumerate(nodes):
                values = {k: v for k, v in asdict(node).items() if k != 'drawing_id'}
                entry = {'type': type(node).__name__, 'values': values, 'drawing': None}
                result = renderer.canny_result(node) if renderer and isinstance(node, CannyEdge) else None
                if result:
                    drawing = Path(directory) / 'drawing.tsecanny'
                    save_drawing(drawing, node, result)
                    total += drawing.stat().st_size
                    if total > MAX_BYTES - MAX_MANIFEST:
                        raise ValueError('Transform drawings exceed the file size limit.')
                    entry['drawing'] = f'drawings/{index}.tsecanny'
                    archive.write(drawing, entry['drawing'])
                manifest['nodes'].append(entry)
            encoded = json.dumps(manifest, allow_nan=False).encode('utf-8')
            if len(encoded) > MAX_MANIFEST:
                raise ValueError('Transform manifest is too large.')
            archive.writestr('stack.json', encoded)
        os.replace(temporary, path)


def read_stack(path):
    """Validate every member and drawing before changing the live stack."""
    from .drawing_file import read_drawing
    try:
        with zipfile.ZipFile(path) as archive:
            entries = archive.infolist()
            if len(entries) > MAX_NODES + 1 or len({e.filename for e in entries}) != len(entries):
                raise ValueError('Invalid transform archive members.')
            if sum(e.file_size for e in entries) > MAX_BYTES or archive.getinfo('stack.json').file_size > MAX_MANIFEST:
                raise ValueError('Transform file is too large.')
            manifest = json.loads(archive.read('stack.json'))
            if manifest['format'] != 'tse-transform-stack' or type(manifest['version']) is not int or manifest['version'] != 1:
                raise ValueError('Unsupported GPU transform file. Java transform files require a separate importer.')
            output = validate_output(manifest['output'])
            if not isinstance(manifest['nodes'], list) or len(manifest['nodes']) > MAX_NODES:
                raise ValueError('Invalid transform count.')
            nodes, drawings, expected = [], {}, {'stack.json'}
            payload_bytes = 0
            with tempfile.TemporaryDirectory() as directory:
                for index, entry in enumerate(manifest['nodes']):
                    node = decode_node(entry['type'], entry['values'])
                    name = entry['drawing']
                    if name is not None:
                        if not isinstance(node, CannyEdge) or name != f'drawings/{index}.tsecanny':
                            raise ValueError('Invalid drawing reference.')
                        expected.add(name)
                        temporary = Path(directory) / 'drawing.tsecanny'
                        temporary.write_bytes(archive.read(name))
                        package = read_drawing(temporary, node.drawing_id)
                        payload_bytes += sum(map(len, package[2].values()))
                        if payload_bytes > MAX_BYTES:
                            raise ValueError('Combined drawing payloads exceed the file size limit.')
                        if package[0] != node:
                            raise ValueError('Drawing settings differ from its transform.')
                        drawings[node.drawing_id] = package
                    nodes.append(node)
            if expected != {e.filename for e in entries}:
                raise ValueError('Unexpected transform archive members.')
            return tuple(nodes), output, drawings
    except (KeyError, TypeError, zipfile.BadZipFile, json.JSONDecodeError) as exc:
        raise ValueError(f'Invalid GPU transform file: {exc}') from exc
