# Step 1 — neighborhood stages and GPU ownership

Implemented against **step 1 in `canny-edge-plan.md`**. The deliverable is a real
upstream-input/luminance/Gaussian GPU pipeline with lifecycle and cache management.
It does not add an unfinished Canny node to the transform picker. Gradients,
suppression, hysteresis, graph extraction, fitting, and editing remain later steps.

## Implemented execution path

`tse_gpu/neighborhood.py` owns each stable node ID's accepted result and pending
generation. Small immutable `NeighborhoodSettings` values are separate from GL
textures, buffers, programs, and fences. `Renderer.neighborhood` creates this
owner lazily, in the renderer's existing current context.

1. Render the supplied upstream prefix into one RGBA8 working-grid texture using
   the existing inverse-sampling evaluator. Coordinate transforms remain composed
   within every centered subsample; no intermediate texture is created per node.
2. Compute encoded RGB luminance into R32F, with Java's byte rounding and weights.
3. Compute the legacy independent X and Y Gaussian convolutions into two R32F
   textures. These are the `xConv`/`yConv` inputs to the later gradient passes,
   not a replacement two-dimensional blur or a Sobel approximation. Kernel cutoff,
   weights, and border exclusion follow the Java code. Python prepares at most
   fifteen scalar coefficients; it never iterates image pixels.

Each stage submits 256×256-pixel tiles with 8×8 compute workgroups. Input tiles use
global working-image sample coordinates, including at partial right/bottom tiles.
Working textures use physical GL bottom-up rows / Java Y-up coordinates; the
uploaded source retains its established top-row-first layout. Tests independently
check whole-image output against the tiled upstream texture, including alpha,
non-square dimensions, masks, inverse ordering, and supersampling.

Luminance ignores alpha after rendering the working input, as the legacy detector
does. The existing premultiplied upstream sampler already removes hidden RGB under
fully transparent source pixels. The Java detector fixture feeds its own RGB
directly, so the array-parity test makes that fixture opaque to compare the same
RGB values; it does not assert that hidden transparent RGB survives the upstream
rendering stage.

Qt's paint loop advances at most two tiles per paint, then renders its normal
preview. `Preview.request_neighborhood()` and `cancel_neighborhood()` make the
widget context current. The actual Qt framebuffer is explicitly rebound on entry
and restored after dispatch; its viewport is restored too. Resize never reuploads
the source. A completion fence is polled with timeout zero before publishing.
There is no routine `finish()`, waiting readback, or full-image transfer in this path.

## Capability and library verification

Installed versions match the pins: **PySide6 6.12.1, ModernGL 5.13.0, Pillow 13.0.0**.
No dependencies were added. Qt probes for a desktop 4.3 context after QApplication
exists and before the widget is shown. If that probe cannot supply 4.3, existing
transforms retain their 3.3 context path. The actual negotiated context is checked
again for Canny; there is no CPU processing fallback.

`gl_compute.py` supplies the small queries and nonblocking fences not exposed by
the installed ModernGL API. It resolves functions from the current desktop GL
driver on Windows/Linux and checks:

- GL version ≥4.3, texture/renderbuffer dimension limits;
- SSBO binding/block counts and block-size limit (the implemented kernel uses
  one 64-byte SSBO);
- compute sampler/image counts, workgroup dimensions, invocation count, and
  dispatch-count limits;
- RGBA8 framebuffer support and R32F image load/store support.

The shader compiler and actual resource allocations remain additional checks.
Passing these checks does not promise support for later graph buffers or their
larger memory demands. Other platforms receive an explicit compute-unavailable
result while their existing supported renderer can continue.

References used to verify context/dispatch behavior:
[Qt QOpenGLContext](https://doc.qt.io/qtforpython-6/PySide6/QtGui/QOpenGLContext.html),
[ModernGL context and barriers](https://moderngl.readthedocs.io/en/stable/reference/context.html),
and [ModernGL timer queries](https://moderngl.readthedocs.io/en/stable/reference/query.html).
The published stable ModernGL pages currently identify 5.12; the corresponding
APIs were also inspected and executed locally against the pinned 5.13 installation.

## Ownership, invalidation, and cancellation

| Change | Behavior |
| --- | --- |
| Source replacement | Increment source generation; cancel dependent pending work and release generated caches. There is no authored drawing yet to discard. |
| Upstream values/order/Use, working size, or working supersampling | Regenerate working input, luminance, and convolution. Disabled prefix nodes are effective identity; editing their bypassed values reuses the cache. |
| Gaussian radius/kernel width | Reuse matching input/luminance textures and rerun only convolution. Completed stages of an otherwise unfinished job are reusable too. |
| Downstream style/transform, preview size/tab, or final export dimensions/samples | Not part of the supplied upstream prefix/key; keep stage data. Ordinary preview/export still use the existing renderer path. |
| Same request | Reuse accepted result or the already pending generation. Shader programs remain compiled. |
| Node removal | Explicit `release_node(node_id)` cancels that node's job and releases its cached result. Independent IDs own independent drawing caches. |
| Context cleanup | Release all node resources, pending/retired jobs, SSBOs, fences, and compute programs while the Qt context is current. Cleanup is idempotent. |

Last accepted results stay valid while replacement work computes. Jobs publish
only if they are still that node's current pending generation. Cancelled jobs
cannot replace newer work. In-flight resources retire behind a fence and remain
included in memory accounting until the fence signals. Reused textures are
reference-counted across accepted, pending, and retired generations.

Allocation failures and over-budget requests leave the accepted result intact.
The owner counts stage runs/revisions, dispatches, shader builds, cache hits,
cancellations, allocations, live/high-water payload bytes, and small kernel uploads.
These are application operations and payload sizes, not driver-internal transfer
counts or physical VRAM measurements.

## Measured cost and memory review

One warmed run on the **RTX 4090, Windows, NVIDIA 621.47, OpenGL 4.3** produced:

| Working grid | Initial GPU elapsed | Initial total request/dispatch/wait | Gaussian edit GPU elapsed | Cached texture payload | Gaussian edit peak payload |
| --- | --- | --- | --- | --- | --- |
| 1024² | 0.77 ms | 3.12 ms | 0.075 ms | 16 MiB | 24 MiB + 64 B |
| 2048² | 1.92 ms | 5.02 ms | 0.261 ms | 64 MiB | 96 MiB + 64 B |
| 4096² | 7.75 ms | 16.01 ms | 1.116 ms | 256 MiB | 384 MiB + 64 B |

The [machine-readable capture](step-1-benchmark.json) includes all limits, timings,
request-allocation costs, and counters. There was **one source upload, zero image
readbacks, two compute shader builds**, and zero retained stage payload bytes after
releasing the caches. Gaussian edits reran convolution without rerendering input or
recomputing luminance. Timer results are tiny diagnostic readbacks, not image data.

This benchmark submits all tiles promptly for throughput measurement; it is not
the end-to-end latency of Qt's two-tiles-per-paint scheduling. Compilation/context
startup are excluded, and GPU elapsed queries can include dispatch-feed gaps.
These timings do not predict the cost of the rest of Canny or a lower-power GPU.

The production owner has a **256 MiB payload budget**. The diagnostic benchmark
explicitly raises it to 512 MiB to exercise 4096². Initial preparation costs
`16 × pixels + 64` bytes. A radius-only replacement peaks at `24 × pixels + 64`;
a complete same-size upstream replacement can peak at `32 × pixels + 64` while
retaining the accepted result. Other node caches and retired work also count.
Device dimension limits are checked before allocation; no silent size reduction
or truncated processing is performed.

**Review recommendation:** use up to 2048² as an initial product test size while
subsequent Canny stages are added. Keep the memory budget as the current internal
limit, rather than promise a final supported image size from step 1 alone. More
intermediates and graph/segment buffers will need their own measurements.

## Smaller-device validation target

The next hardware target is **Intel UHD Graphics 620**, on Windows with Intel's
driver and on Linux with the hardware Mesa driver. Intel lists this family with
OpenGL 4.6 support; the application still requires the actual negotiated 4.3
context and all runtime limits to pass. [Intel supported APIs](https://www.intel.com/content/www/us/en/support/articles/000005524/processors.html).

Run the unit/Qt suites and the 1024²/2048² benchmark with a 128 MiB stage budget.
Record driver, actual context, GPU timings, peak payloads, and cancellation/input
responsiveness. Over-budget upstream replacement should fail cleanly and preserve
the accepted result. **That GPU and Linux validation are not available in this
workspace and have not been run.** No lower-device performance claim is made.

## Reproduce and validate

From `gpu-app/`:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m tests.smoke_ui
.\.venv\Scripts\python.exe -m tests.smoke_overlays
.\.venv\Scripts\python.exe -m tests.smoke_neighborhood
.\.venv\Scripts\python.exe tools/benchmark_neighborhood.py
# Smaller-device profile:
.\.venv\Scripts\python.exe tools/benchmark_neighborhood.py --sides 1024 2048 --memory-budget-mib 128
```

The nine new real-GL tests cover Java luminance/convolution parity, tiled global
sampling, effective-prefix cache keys, completed-stage reuse, cancellation/stale
publication, source replacement, memory/partial-allocation failure, and resource
release. The additional Qt smoke test exercises the actual widget's asynchronous
paint scheduling, resize, FBO restoration, cancellation, and cleanup with work
pending. Its explicit texture inspections are test-only.

Validation completed on the Windows RTX 4090: **62 unit/GPU tests passed**, along
with the existing UI and overlay smoke tests and the new neighborhood smoke test.
The 128 MiB benchmark profile also passed on this GPU; that is a budget check,
not a substitute for running on the smaller-device/Linux target.
