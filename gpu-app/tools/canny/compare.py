"""Compare two captures without treating arbitrary overlap priority as stable."""
from pathlib import Path
import argparse
import gzip
import json


def load(path):
    with gzip.open(path, 'rt', encoding='utf-8') as stream:
        return json.load(stream)


def differences(left, right, path=''):
    if isinstance(left, dict) and isinstance(right, dict) and left.keys() == right.keys():
        return [item for k in left for item in differences(left[k], right[k], f'{path}.{k}')]
    if isinstance(left, list) and isinstance(right, list) and len(left) == len(right):
        return [item for i, (a, b) in enumerate(zip(left, right)) for item in differences(a, b, f'{path}[{i}]')]
    return [] if left == right else [dict(path=path, first=left, second=right)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('first', type=Path)
    parser.add_argument('second', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    first = json.loads((args.first / 'index.json').read_text(encoding='utf-8'))
    second = json.loads((args.second / 'index.json').read_text(encoding='utf-8'))
    if first != second:
        raise SystemExit('Capture indexes differ; compare schema/case sets first.')
    changed = []
    for case in first['cases']:
        changed += differences(load(args.first / case['data']), load(args.second / case['data']), case['name'])
    pngs = sorted(p.name for p in args.first.glob('*.png'))
    changed_pngs = [name for name in pngs if (args.first / name).read_bytes() != (args.second / name).read_bytes()]
    report = dict(cases_compared=len(first['cases']), pngs_compared=len(pngs), data_differences=changed, png_differences=changed_pngs)
    text = json.dumps(report, indent=2) + '\n'
    if args.output:
        args.output.write_text(text, encoding='utf-8')
    print(text, end='')


if __name__ == '__main__':
    main()
