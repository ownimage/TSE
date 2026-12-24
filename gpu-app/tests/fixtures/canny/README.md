# Legacy Canny evidence fixtures

These are captured outputs of the unchanged Java application, not a production
CPU implementation. Review [known defects and comparison rules](../../../docs/canny/README.md)
before using a value as a GPU acceptance target.

`index.json` lists 16 cases. Each case has a gzip-compressed UTF-8 JSON file and,
where appropriate, PNG masks/renders. `controls.json` contains live metadata for
transform/generation controls. `provenance.json` records source, saved-input,
exporter, and compiled-class SHA-256 digests. `files.json` records artifact digests.
The fixtures are approximately 5 MB compressed, dominated by saved drawing data.

- Arrays are row-major `index = x + y * width` in **Java Y-up** coordinates.
  PNG row zero is the top row: PNG Y = height − 1 − Java Y.
- Edge/node coordinates are integer grid positions. Chain `pixels` retain traversal
  order. Chain records are sorted by their pixel sequence for readable comparison;
  color breaks ties for coincident chains. This sort does not establish a rendering
  priority. `nodes` records raster flags; `node_links` separately records the actual
  node objects and their indices into the sorted chain array. Missing references
  are preserved as −1 and counted, not silently discarded.
- Vertex/control-point positions and lengths use Java's height-normalized metric:
  X = (pixel X + .5) / height and Y = (pixel Y + .5) / height. The domain width in
  this metric is width / height. Convert public unit-square coordinates and origins
  explicitly when comparing with the GPU renderer.
- Segments identify straight/quadratic type, indices, start positions, endpoints,
  stored quadratic coefficients/control point, and computed legacy length. Nonfinite
  legacy numbers are explicit strings `"NaN"`, `"Infinity"`, `"-Infinity"`.
- `stages` preserve all twelve approximation calls in application order. The raw
  detector mask precedes `writeEdges`; `detector_map` captures that method's output,
  which may already apply local cleanup through `setEdge`.
- `quadratic` is a deliberately authored analytic curve, separating render behavior
  from approximation. Its map contains geometry without raster edge pixels. Its
  overlap probe contains two coincident chains with distinct overrides.
- Styled PNGs evaluate the original Java service and `TransformResult` accumulation
  at centered 2×2 samples, followed by opaque white. They show the Canny drawing,
  not the complete upstream/source image. Full-stack appearance is in UI screenshots.
- Saved `.transform` files are decoded by their original reader/upgrade service.
  Existing saved geometry/settings are captured; detection is not rerun for them.

## Reproduce

First build Perception and framework with Java 11 using the repository's existing
build instructions. The harness expects `perception/target/Crunchify/lib`,
`perception/target/classes`, and `framework/target/classes`. It requires a full JDK.

From the repository root on Windows:

```powershell
.\gpu-app\.venv\Scripts\python.exe gpu-app/tools/canny/capture.py
.\gpu-app\.venv\Scripts\python.exe gpu-app/tools/canny/review.py gpu-app/.test-output/canny-capture gpu-app/.test-output/canny-review
.\gpu-app\.venv\Scripts\python.exe -m unittest discover -s gpu-app/tests -p test_canny_contract.py -v
```

The capture uses `JAVA_HOME` or `--java-home`; this workspace's ignored
`.java-tools/jdk-11*` is a convenience default. Use the corresponding Python path
on Linux. No new Maven plugin/dependency or runtime application dependency is
introduced. Compilation, process property files, and default capture output stay
under ignored `.test-output`. `--output PATH` chooses a comparison directory;
regenerating does not automatically replace these pinned fixtures.

To compare a new capture, run `gpu-app/tools/canny/compare.py` with the pinned
fixture directory and the generated directory as its two arguments. It reports
exact differences in case data and PNG bytes; it does not silently normalize away
the colored-overlap discrepancy.

`LegacyCannyCapture.java` invokes real Java methods. Reflection exposes private
detector stages and initializes the single-sample batch for instrumentation only.
The headless view-factory adapter supplies properties/history containers and fails
if a real view is requested. The detector is explicitly SINGLE_THREAD with UI
parameter defaults. Hardware-dependent Aparapi backend parity is not established
by this fixture pack.

Contract tests validate captured evidence, including demonstrated defects. They
do not assert that the future implementation should reproduce those defects.
