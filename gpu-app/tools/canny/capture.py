"""Run the unchanged Java implementation as a test-only Canny behavior oracle."""
from pathlib import Path
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[3]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'gpu-app/.test-output/canny-capture')
    parser.add_argument('--java-home', type=Path, default=os.environ.get('JAVA_HOME'))
    args = parser.parse_args()
    java_home = args.java_home
    if java_home is None:
        local = sorted((ROOT / '.java-tools').glob('jdk-11*'))
        java_home = local[0] if local else None
    suffix = '.exe' if os.name == 'nt' else ''
    java = str(java_home / 'bin' / ('java' + suffix)) if java_home else shutil.which('java')
    javac = str(java_home / 'bin' / ('javac' + suffix)) if java_home else shutil.which('javac')
    libs = ROOT / 'perception/target/Crunchify/lib'
    if not java or not javac or not libs.is_dir():
        parser.error('Build perception/framework first and supply a Java 11 JDK via --java-home or JAVA_HOME.')
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    classes = ROOT / 'gpu-app/.test-output/canny-java/classes'
    classes.mkdir(parents=True, exist_ok=True)
    cp = os.pathsep.join(map(str, [classes, ROOT / 'perception/target/classes', ROOT / 'framework/target/classes', libs / '*']))
    source = Path(__file__).with_name('LegacyCannyCapture.java')
    subprocess.run([javac, '--release', '11', '-proc:none', '-cp', cp, '-d', str(classes), str(source)], check=True, cwd=ROOT)
    command = [java, '-Xmx4g', '-Xss8m', '-Djava.awt.headless=true', '-Djava.util.concurrent.ForkJoinPool.common.parallelism=1', '-cp', cp,
               'com.ownimage.perception.transform.cannyEdge.LegacyCannyCapture', str(ROOT), str(output)]
    # Services reads properties relative to cwd. Keep oracle process state isolated
    # from the original app's recent/default property files.
    work = ROOT / 'gpu-app/.test-output/canny-java/work'
    work.mkdir(parents=True, exist_ok=True)
    with (output / 'capture.log').open('w', encoding='utf-8') as log:
        result = subprocess.run(command, cwd=work, stdout=log, stderr=subprocess.STDOUT)
    if result.returncode:
        print((output / 'capture.log').read_text(encoding='utf-8')[-6000:], file=sys.stderr)
        raise SystemExit(f'Java capture failed ({result.returncode}); see {output / "capture.log"}')
    # Content digests provide reproducibility/provenance, not security claims.
    paths = [source, ROOT / 'NY2.transform', ROOT / 'Newcastle.transform',
             ROOT / 'perception/src/test/resources/com/ownimage/perception/pixelMap/services/NY2.transform']
    paths += sorted((ROOT / 'perception/src/main/java/com/ownimage/perception/pixelMap').rglob('*.java'))
    paths += sorted((ROOT / 'perception/src/main/java/com/ownimage/perception/transform/cannyEdge').rglob('*.java'))
    paths += [ROOT / 'perception/src/main/java/com/ownimage/perception/transform/CannyEdgeTransform.java',
              ROOT / 'perception/src/main/java/com/ownimage/perception/render/TransformResult.java',
              ROOT / 'framework/src/main/java/com/ownimage/framework/util/KColor.java']
    paths += sorted((ROOT / 'perception/target/classes/com/ownimage/perception/pixelMap').rglob('*.class'))
    paths += sorted((ROOT / 'perception/target/classes/com/ownimage/perception/transform/cannyEdge').rglob('*.class'))
    paths += [ROOT / 'perception/target/classes/com/ownimage/perception/transform/CannyEdgeTransform.class',
              Path(__file__).resolve()]
    provenance = {p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}
    (output / 'provenance.json').write_text(json.dumps(provenance, indent=2) + '\n', encoding='utf-8')
    artifacts = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(output.iterdir())
                 if p.suffix in ('.gz', '.png', '.json') and p.name != 'files.json'}
    (output / 'files.json').write_text(json.dumps(artifacts, indent=2) + '\n', encoding='utf-8')
    print(output)


if __name__ == '__main__':
    main()
