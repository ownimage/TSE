# Step 6 — pixel and chain editor

Select an applied **Canny Edge** node and choose **Edit pixels and chains…**.
The editor uses the main preview, source texture and GL context. Its tool window
shows progress, local history, sparse-delta bytes and retained geometry bytes.
The drawing stays private until Apply; normal PNG export uses the last applied
drawing throughout editing.

![Drawing editor in the main preview](ui/gpu-editor-main.png)

![Pixel, chain and review controls](ui/gpu-editor-tools.png)

## Tools and review

- On, Off, Toggle, and line from the previous click. Capsules fill gaps between
  mouse events. Toggle visits are deduplicated across a gesture. Toggle/vertex
  tools use one pixel; other brushes support diameters 1–50 working pixels.
- Delete touched chains, Keep only the chosen chain, color/reset, thickness/reset
  from length and four-class remapping. Style tools affect touched chains or the
  whole drawing; they retain geometry and spatial indices.
- Add fitting vertices; Shift-click removes an interior vertex. Endpoints stay
  fixed. Constraints survive refits and Undo/Redo. Free control-handle dragging
  remains outside this milestone.
- Styled curves, authored pixels, nodes, vertices, centerlines, control polygons
  and a grid once pixels are at least eight screen pixels wide. Dense guides run
  on GPU; Qt draws the sparse cursor ring.
- Wheel zoom (1–128×), middle-drag or Space+drag pan, Fit view. Mapping uses Qt's
  actual image rectangle/device-pixel ratio.
- GPU picking returns a 128-byte epoch-tagged result. Junctions require explicit
  candidate choice. Outdated results are discarded; hover downloads no map.
- Copy selected chain diagnostics explicitly extracts that chain's native pixel
  indices and segment records as `tse-canny-chain-v1` JSON. Each 96-byte record
  has four uint32 IDs, sixteen float32 geometry/metric values and four uint32
  flags; geometry is height-normalized Y-up. If the system clipboard is
  unavailable, the text/save dialog provides the payload.

With automatic updates off, pixels remain visible but Update curves is required
before chain editing or Apply. Explicit updates have their own local history
entry. Editor Line Tolerance/Curve Preference refit authored pixels/constraints.
The generation dialog routes authored refits into this editor; explicit Generate
replaces pixels from the upstream image.

## Exact history and memory

The exact legacy checkpoint guarantee is preserved using different GPU storage.
Undo restores stored bytes, versions and fit settings; it never regenerates an
approximation of a prior drawing.

The authored map and derived flags/component cache have one private mutable
workspace. A gesture records **32 bytes per changed pixel/constraint plus 16 bytes
per changed cache cell**. Normal automatic updates store no per-gesture map or
dirty-bitmap snapshot. Manual dirty batches retain small bitmaps where needed:
eight bytes per 32 working pixels. Scan/work/continuation buffers are reused.

Unchanged components share immutable records. The Python component directory is
a persistent tree: history copies changed search paths, not the whole directory.
Explicit reference release keeps GL cleanup in its owner context. Only affected components are
retraced/fitted from authored pixels. Detector resources and unrelated geometry
stay intact. Whole-grid scans still compact deltas and build the affected mask;
a single-pixel edit is not constant-time work.

**Derived geometry is not fully delta-compressed.** A changed connected component
can retain a replacement bank of pixels, chains, adjacency, fits and index data.
If most of the drawing is one component, that bank can be large. It lives in a
fixed **16 MiB** shared arena; unchanged components and identical buffer aliases
share ranges. Released ranges retire behind nonblocking fences.

Local history has a **32 MiB delta/metadata budget and 64-entry limit**. Oldest
entries also retire when the arena needs contiguous capacity. The UI reports
released entries. Accepted/outer-history pins cannot be overwritten. If a new
bank cannot fit alongside those pins, the editor retains the accepted drawing
and reports failure; the dirty gesture remains undoable. Oversized pixel gestures
roll back. Large component edits shorten retained history rather than growing
memory without bound.

Apply makes one final set of map/cache/constraint textures (20 bytes per working
pixel) and retains component banks by reference. It creates one outer Undo change.
Cancel discards the workspace. Generation replacement/discard use the same outer
ownership model, with up to sixteen outer changes retained by reference.
There is no per-pixel graph snapshot. All payload, including scratch, pins and
retired work, shares the existing **256 MiB** budget.

## Measurements and verification

The [benchmark](step-6-benchmark.json) ran on Windows / RTX 4090 / OpenGL 4.3,
driver 621.47. Twenty endpoint toggles on two-line 512² and 1024² drawings retained
**1,280 bytes of map/cache undo deltas**. Retained arena payload, including history,
was 499,440 / 995,056 bytes; no per-gesture map snapshots were made. The unrelated
component retained identity. A 1024² R32UI map alone occupies 4,194,304 bytes.

Warm command throughput including component reconstruction averaged 76.6 / 122.6
ms. Undo/Redo took 2.4–2.7 ms. These runs feed 32 dispatches at a time; Qt feeds
two total per paint, so these are not measured UI-latency claims. The provisional
50 ms brush / 100 ms style targets remain unestablished. 1024² tracked peak
payload was 227,162,784 bytes. 2048²/4096² graph generation already exceeds the
default budget. Dense components can independently exceed the 16 MiB arena.

The 114-test suite and all seven real-Qt smoke suites passed on this Windows GPU.
Ten editor tests cover sparse repeated toggles, eviction/rollback, exact history,
shared components, record-only styles, keep/delete, split/merge conflicts, vertex
constraints/settings, manual updates, obsolete picks, Apply/reopen and frozen
upstream versions. The editor smoke uses actual gestures for tools, rapid strokes,
line anchors, Escape, zoom/pan/resize, local/outer history, Apply/Cancel, diagnostics
and guide-free accepted export. The environment's clipboard is unavailable; the
text/save fallback was verified. Linux and Intel UHD 620 remain untested.

From `gpu-app`:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m tests.smoke_editor
.\.venv\Scripts\python.exe tools/benchmark_editor.py
```

Run the existing six smoke suites when changing dispatch/preview/ownership.
Java, dependencies and captured fixtures remain unchanged. Drawing/project
persistence is milestone 7; PNG export remains the full inverse-sampling stack.
