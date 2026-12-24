"""Capture solid-image raster borders from the unchanged Java detector."""
from pathlib import Path
import argparse
import hashlib
import json
import os
import subprocess

ROOT=Path(__file__).resolve().parents[3]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,default=ROOT/'gpu-app/.test-output/canny-raster-solid.json')
    parser.add_argument('--java-home',type=Path)
    args=parser.parse_args()
    home=args.java_home or next((ROOT/'.java-tools').glob('jdk-11*'),None)
    if home is None:parser.error('Supply --java-home pointing to a Java 11 JDK.')
    suffix='.exe' if os.name=='nt' else ''
    classes=ROOT/'gpu-app/.test-output/canny-java/classes';classes.mkdir(parents=True,exist_ok=True)
    work=ROOT/'gpu-app/.test-output/canny-java/work';work.mkdir(parents=True,exist_ok=True)
    cp=os.pathsep.join(map(str,(classes,ROOT/'perception/target/classes',ROOT/'framework/target/classes',ROOT/'perception/target/Crunchify/lib/*')))
    source=Path(__file__).with_name('LegacyRasterProbe.java')
    subprocess.run([str(home/'bin'/('javac'+suffix)),'--release','11','-proc:none','-cp',cp,'-d',str(classes),str(source)],check=True,cwd=work)
    result=subprocess.run([str(home/'bin'/('java'+suffix)),'-Djava.awt.headless=true','-cp',cp,
        'com.ownimage.perception.transform.cannyEdge.LegacyRasterProbe'],check=True,cwd=work,capture_output=True,text=True)
    data=json.loads(result.stdout)
    paths=(source,ROOT/'perception/src/main/java/com/ownimage/perception/transform/cannyEdge/CannyEdgeDetector.java',
           ROOT/'perception/target/classes/com/ownimage/perception/transform/cannyEdge/CannyEdgeDetector.class')
    data['provenance']={p.relative_to(ROOT).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}
    data['coordinates']='Java Y-up, x/y/magnitude triples; suppression before hysteresis/cleanup'
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(data,indent=2)+'\n',encoding='utf-8')
    print(args.output)


if __name__=='__main__':main()
