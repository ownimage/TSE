"""Summarize a Java Canny capture and make a labeled review contact sheet."""
from pathlib import Path
import argparse
import gzip
import json
import textwrap
from PIL import Image, ImageDraw, ImageFont


def load(path):
    with gzip.open(path, 'rt', encoding='utf-8') as stream:
        return json.load(stream)


def nonfinite(value):
    if isinstance(value, dict):
        return sum(nonfinite(v) for v in value.values())
    if isinstance(value, list):
        return sum(map(nonfinite, value))
    return int(isinstance(value, str) and value in ('NaN', 'Infinity', '-Infinity'))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('capture', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    index = json.loads((args.capture / 'index.json').read_text(encoding='utf-8'))
    rows = []
    for case in index['cases']:
        value = load(args.capture / case['data'])
        m = value.get('final', value.get('map'))
        if m is None and 'stages' in value:
            m = value['stages'][-1]['map']
        if m is None:
            continue
        rows.append(dict(name=case['name'], width=m['width'], height=m['height'],
                         edges=len(m['edges']), nodes=len(m['nodes']), chains=len(m['chains']),
                         node_records=len(m['node_links']), dangling_node_chain_references=m['dangling_node_chain_references'],
                         segments=m['segment_count'], quadratics=sum(s['kind'] == 'quadratic' for c in m['chains'] for s in c['segments']),
                         nonfinite_geometry_values=nonfinite(m)))
    (args.output / 'summary.json').write_text(json.dumps(rows, indent=2) + '\n', encoding='utf-8')
    # Pixel masks use nearest-neighbor enlargement; style renders are shown at
    # their actual resolution. This sheet is a diagnostic layout, not an oracle.
    tiles = [('detector-default-input.png', 'Detector input (includes transparent RGB)'),
             ('detector-default-raw.png', 'Raw detector edges'),
             ('saved-ny2-styled.png', 'NY2 drawing / white background'),
             ('saved-newcastle-styled.png', 'Newcastle drawing / white background'),
             ('quadratic-Square.png', 'Quadratic / constant width'),
             ('quadratic-Straight.png', 'Quadratic / straight taper'),
             ('quadratic-Curved.png', 'Quadratic / curved taper'),
             ('quadratic-shadow.png', 'Quadratic / shadow'),
             ('junction-cleaned.png', 'Junction after cleanup'),
             ('loop-styled.png', 'Loop / fitted curves'),
             ('arc-input.png', 'Disconnected curved pixel input'),
             ('arc-styled.png', 'Cleaned and fitted curved input')]
    font = ImageFont.load_default(size=14)
    sheet = Image.new('RGB', (4 * 280, 3 * 300), '#e9e9e9')
    draw = ImageDraw.Draw(sheet)
    for i, (file, label) in enumerate(tiles):
        image = Image.open(args.capture / file).convert('RGBA')
        bg = Image.new('RGBA', image.size, 'white')
        bg.alpha_composite(image)
        image = bg.convert('RGB')
        image.thumbnail((256, 256))
        if image.width < 128:
            image = image.resize((256, 256), Image.Resampling.NEAREST)
        x, y = (i % 4) * 280, (i // 4) * 300
        sheet.paste(image, (x + (280 - image.width) // 2, y + 5))
        draw.multiline_text((x + 8, y + 267), '\n'.join(textwrap.wrap(label, 33)), font=font, fill='black', spacing=2)
    sheet.save(args.output / 'baselines.png')
    controls = json.loads((args.capture / 'controls.json').read_text(encoding='utf-8'))
    lines = ['# Captured control defaults', '',
             'Fresh Java objects, without saved-project overrides. Bounds/steps are read from live control metadata.', '',
             '| Owner / property | Label | Default | Bounds | Step |',
             '| --- | --- | --- | --- | --- |']
    for c in controls:
        bounds = f"{c['min']}–{c['max']}" if 'min' in c else '—'
        lines.append(f"| {c['owner']} / `{c['property']}` | {c['label']} | {c['default']} | {bounds} | {c.get('step', '—')} |")
    (args.output / 'controls.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print(json.dumps(rows, indent=2))


if __name__ == '__main__':
    main()
