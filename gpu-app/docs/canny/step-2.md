# Step 2 — complete GPU raster Canny

Implemented **step 2 of `canny-edge-plan.md`**, extending the step 1 resource
owner. The output is an accepted binary edge texture plus retained diagnostic
stages. Graph cleanup, ordered chains, Bézier fitting, styled evaluation, editing,
and persistence remain subsequent milestones. Canny is still absent from the
public transform picker.

## Execution and compatibility

`tse_gpu/raster_canny.py` adds immutable `CannySettings` and a GPU job with these
stages: upstream input, luminance, histogram/remap, normalized luminance, X/Y
Gaussian convolution, X/Y derivatives, interpolated nonmaximum suppression,
strong/weak classification, connected components, strong-component reduction,
and binary edge emission. Python prepares at most fifteen Gaussian and derivative
coefficients; every pixel calculation and graph connectivity calculation runs
on the GPU in the renderer's existing OpenGL context.

The existing upstream sampler rasterizes the composed inverse-sampling prefix
once at the requested working size/sampling. Encoded RGB luminance uses Java's
float products, left-associated sums, and rounding. `precise` arithmetic avoids
driver FMA/reassociation changing half-integer decisions. Luminance ignores alpha
after upstream rendering. As in step 1, premultiplied source sampling removes
hidden RGB under alpha zero; direct Java detector fixtures are made opaque in
array-parity tests to compare identical RGB inputs.

Normalization preserves the unusual Java inverse-CDF table: initialize remap to
zero; for each cumulative histogram target, fill indices after the previous
target with the current intensity. It is not a conventional CDF lookup. Products
use exact extended unsigned arithmetic to avoid the legacy signed `sum * 255`
overflow on large grids. The histogram/table remain cached even when normalization
is off, supporting diagnostics and subsequent toggling.

Gaussian cutoff/coefficients, separate X/Y convolution inputs, derivative signs,
asymmetric derivative borders, all four interpolated suppression branches, tie
directions, magnitude truncation/scaling and saturation follow the executable
Java formulas. Suppression rounds double-precision gradient length back to float,
matching Java's `Math.hypot` usage. Intermediate borders are explicitly zeroed;
sampling across dispatch-tile boundaries uses the complete textures.

Those bounds also preserve a visible legacy artifact: an 83×71 solid gray/white
image produces 28 suppressed corner-border candidates rather than an empty map.
A new [solid-border fixture](../../tests/fixtures/canny-raster-solid.json), captured
directly from the unchanged Java class, verifies their positions and magnitudes
exactly. This milestone does not silently replace the legacy border treatment
with padded convolution. Black maps and maps too small for the kernel remain empty.

Thresholds use the UI's 0–100 values with Java float scaling and rounding. Strong
pixels qualify independently of low threshold, preserving low-greater-than-high
behavior. Zero magnitude is always background, including when thresholds round
to zero; this avoids the legacy zero-valued recursion/visited-marker defect.

Hysteresis intentionally fixes discrepancy **D1** from the milestone 0 package:
all positive candidates connected to any strong seed through bounded eight-neighbor
adjacency survive. It does not reproduce Java's early-return branch omission.
There is no horizontal seam connection in detector topology. Horizontal repeat
continues to apply when rendering the upstream image, not when joining edge pixels.

## Connectivity, cancellation, and ownership

Each pixel has a fixed-capacity GPU parent/strong record. Candidate parents begin
at their own index. Atomic compare-and-swap hooks a root only toward a lower
index; this monotone rule prevents cycles. Each round visits four forward neighbor
offsets (covering all eight-neighbor links) and then compresses parent paths.
Root traversal has a sixteen-hop limit per invocation; incomplete traversal,
successful hooks, conflicting hooks, and outstanding compression all mark the
round as changed. More rounds continue the work instead of truncating traversal.

A complete union/compression sweep with no change proves every candidate is
linked to its component root and every neighbor link is represented. Only then
does a GPU reduction mark components containing a strong seed and emit edges.
No append queues or variable capacities can overflow. The default 128-round guard
reports failure without publishing a partial map; diagnostics may explicitly
choose a guard between 1 and 4096 rounds through `CannySettings`.

Dispatches remain bounded to 256×256 tiles with 8×8 workgroups. Qt submits at most
two batches per paint. Storage/image/texture-fetch barriers order dependent GPU
access. After each full connectivity round, a buffer-update barrier and a
zero-timeout fence poll precede a **four-byte changed-flag read**. Final publication
also waits for a nonblocking fence. There is no `finish()`, CPU pixel traversal,
or image readback in generation or the diagnostic preview.

Threshold changes retain input, luminance, histogram/remap, normalization,
convolution, gradients and suppressed magnitude. Contrast changes retain
input/luminance/histogram; radius changes retain normalization too. Completed
stages of pending work can be reused. Node IDs own accepted/pending resources;
cancelled work retires behind fences and remains charged to the budget until safe
to release. Cancellation, nonconvergence, allocation failure, and over-budget
requests preserve the previous accepted result. Source replacement invalidates
its dependent results. Shader programs persist across parameter edits.

## Internal diagnostic viewer

From `gpu-app/`:

```powershell
.\.venv\Scripts\python.exe -m tse_gpu.canny_diagnostics path\to\image.png
```

The separate internal workbench uses the existing `Preview` widget, source
texture, Qt framebuffer, and context. It displays working input, luminance,
normalization, both convolutions, signed X/Y gradients, gradient magnitude,
suppressed magnitude, classification, edges, histogram, and remap directly from
GPU resources. Gradient/magnitude diagnostics use display-only tanh/log scaling;
they do not modify the detector values. Strong classification pixels are green;
weak pixels are gray. The viewer provides working dimensions, detector controls,
coalesced regeneration, stage/round progress, and Cancel draft. The accepted result
remains displayed while the replacement computes.

View bounds are a top-left crop of an already generated **full-grid** result.
There is no crop-only detector: the full domain supplies convolution neighborhoods,
histogram statistics, and connectivity to strong seeds outside the displayed
region. The UI states this explicitly. This avoids falsely accepting region edges
without halos or global connectivity. Full-grid draft generation is required even
for a small displayed region.

## Memory and measurements

The existing **256 MiB payload budget** now includes all cached textures, histogram,
scratch buffers, accepted replacements, and retired work. It excludes source/Qt
framebuffers, programs, and driver overhead. For `N` working pixels:

| State | Payload bytes |
| --- | --- |
| Accepted diagnostic stages | `40N + 2048` |
| Initial generation | `48N + 2192` |
| Threshold replacement with accepted result retained | `56N + 2192` |
| Gaussian replacement | `76N + 2192` |
| Contrast replacement | `80N + 2192` |
| Complete upstream replacement at the same size | `88N + 4240` |

At 2048², these mean 160 MiB resident, 192 MiB initial, 224 MiB threshold-edit
peak, and 304 MiB Gaussian-edit peak, plus the small constants. Consequently 2048²
Gaussian/upstream replacements exceed the normal budget. Reduce working dimensions
or explicitly release caches; allocation never silently lowers resolution.
1536² is a useful single-node test size for all replacement types within 256 MiB;
other live nodes/retired drafts reduce available headroom. The viewer defaults to
512². These are raster-stage measurements, not final drawing-size promises.

The [benchmark capture](step-2-benchmark.json) uses Windows, RTX 4090, NVIDIA 621.47,
OpenGL 4.3, and the existing pinned libraries. An explicit **1536 MiB measurement
budget** permits 4096² plus replacement stages. Both clean shapes and deterministic
noise inputs are tested, with one source upload per input and **zero image
readbacks**. Releasing all caches returns tracked stage memory to zero.
Both source patterns are 1024², sampled onto each working grid. Normalization is
enabled; initial radius is 5.61 for clean shapes and 1.8 for noise, with width 13
and low/high 1. Threshold edits use 15/30; Gaussian edits use radius 2 and width 9.

| Input / grid | Initial total | Threshold edit | Gaussian edit |
| --- | --- | --- | --- |
| Clean / 1024² | 15.85 ms | 13.54 ms | 13.61 ms |
| Clean / 2048² | 28.85 ms | 22.95 ms | 24.38 ms |
| Clean / 4096² | 77.23 ms | 63.33 ms | 70.79 ms |
| Noise / 1024² | 12.27 ms | 9.60 ms | 10.79 ms |
| Noise / 2048² | 22.65 ms | 18.21 ms | 22.87 ms |
| Noise / 4096² | 76.58 ms | 59.14 ms | 69.32 ms |

Totals include allocation/request cost and completion polling after warmup.
Compilation/context startup are excluded. Timer-query elapsed intervals include
CPU dispatch-feed and convergence-poll gaps; they are not GPU busy-time figures.
The benchmark feeds up to 64 batches per iteration. **These are throughput
measurements, not Qt's two-batches-per-paint interaction latency**. Connectivity
round counts depend on scheduling; the accepted edge mask does not.

Smaller Intel UHD 620 and Linux validation remain outstanding as recorded in the
step 1 report. No performance or portability result on those targets is claimed.
Runtime gates also check RG32F/R32UI image formats, three compute SSBO bindings/
blocks, fragment diagnostic SSBO support, and the `8N` component-buffer size.
Existing coordinate transforms retain the OpenGL 3.3 path; Canny requires 4.3 and
has no CPU fallback.

## Verification

Eleven added real-GL tests cover both captured Java detector cases (normalization
on/off); exact luminance/remap/suppression; float convolution/gradient tolerance
`1e-5 + 1e-5 * abs(reference)`; half-integer luminance; large histogram products;
non-default derivative coefficients at tile boundaries; noisy, solid and tiny
images; no-seed maps; low/high/zero boundaries; branched and long winding paths;
independent BFS connectivity; threshold/contrast/radius cache reuse; diagnostic
orientation; cancellation during convergence; round-limit failure; budget and
scratch-allocation failure; source invalidation; and complete resource release.
CPU oracles and full-stage inspections exist only in tests.

The added Qt smoke test opens the actual workbench, exercises every diagnostic
stage and region controls, verifies coalesced threshold edits and resource reuse,
cancels during connectivity, rejects an over-budget control request while retaining
the accepted display, checks GL errors while current, and closes with work pending.
Production preview performs zero application image readbacks.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m tests.smoke_ui
.\.venv\Scripts\python.exe -m tests.smoke_overlays
.\.venv\Scripts\python.exe -m tests.smoke_neighborhood
.\.venv\Scripts\python.exe -m tests.smoke_canny
.\.venv\Scripts\python.exe tools/benchmark_canny.py
# Optional Java oracle recapture; requires the existing Java 11 build:
.\.venv\Scripts\python.exe tools/canny/capture_raster_probe.py
```

The Windows RTX 4090 validation passed 73 unit/GPU tests and all four Qt smoke
suites. Java application sources, milestone 0 captures, and dependencies remain
unchanged. The additional solid-border fixture includes source/class provenance.
