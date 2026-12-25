# Step 4 — GPU straight segments and quadratic Béziers

Step 4 of `canny-edge-plan.md` is implemented. Open an image, add **Canny Edge**,
and choose **Generate Edges…**. Its **Review stage** selector now includes:

- Fitted curves and vertices.
- Curves over ordered chains.
- Quadratic control polygons.
- Straight fits and vertices.

The same main preview/context draws all four views directly from retained GPU
records. Amber is straight, mint quadratic, red an endpoint, and violet a
quadratic control point/polygon. View bounds zoom into the completed working grid.
Line Tolerance is measured in working pixels; Curve Preference multiplies that
tolerance for quadratic acceptance. Both default to 1.2, matching Java.
Counts and maximum source-chain error remain visible during review, with bounded
task progress and Cancel during fitting. The controls scroll while Apply/Cancel
remain accessible. Refit current chains uses the displayed input/detector settings;
changed detection settings or stale input require Generate Edges.

![Private fitted-geometry draft in the main app](ui/gpu-fitted-curves-main.png)

**Apply retains fitted geometry with the drawing; normal preview/PNG output still
uses cleaned pixels.** Analytic styled geometry sampling and its spatial index are
step 5. The diagnostic curves use 48 GPU subdivisions per segment for inspection;
this is not the final styled-distance evaluator. Editing and persistence remain
steps 6 and 7. Java sources, dependencies, and original captures are unchanged.

## Executable behavior

`tse_gpu/curve_fitting.py` orchestrates `canny_graph_fit*.glsl`. Python does not
traverse points, make fitting decisions, or download geometry. The implemented
application path follows `PixelChainService.approximate()` and
`approximateCurvesOnly()`, as called by approximation stages 06–08:

1. Extend each straight candidate until the first failed point-distance test,
   retain the last passing endpoint, and continue from that vertex.
2. Search corner positions between adjacent segment midpoints using the Java
   squared-error score, preserving its original-segment evaluation order and
   strict improvement rule.
3. Merge exactly two distinct chain incidences at a node, preserving their
   established vertices. Resolve adjacent merges in compact node order, orient
   both paths to the join, count/scan/fill their combined records, and retain
   closed paths. The raw graph remains immutable for comparisons and identity.
4. For the first quadratic, intersect the endpoint's ±3-pixel local tangent with
   normals at one-quarter/three-quarters of the chord. Search 21 control positions
   from the center outward and retain the farthest passing endpoint.
5. For subsequent quadratics, intersect the previous segment's end tangent with
   each candidate endpoint tangent. Test all span points and the curve midpoint's
   proximity to the whole chain. Fall back to the next established line vertex.

The Java method named `refine()` and its other experimental passes are not called
by this generation path. They were not added as a second approximation algorithm.

Several legacy details are deliberate: the first quadratic search has no midpoint
test; its no-candidate fallback is a line over the whole chain, even if that line
exceeds tolerance. The reversed early-break condition in Java never fires, so the
GPU also searches all candidate endpoints. `SegmentFactory`'s conservative
control-polygon bounds checks, including its minimum-Y check, are preserved.
Lengths use chord length for lines and **control-polygon length** for quadratics.
Start positions accumulate those lengths, preserving later taper behavior.

One explicit merge correction is retained: Java computes oriented temporary
chains but calls its merge with the original arguments. The GPU actually orients
the two inputs, including reversed endpoints and loop closure. None of the ten
pinned generation fixtures contains a distinct-chain merge, so this does not
change their captured geometry. Dedicated GPU record fixtures cover this case.

Closed-loop fitting uses Java's neighbor-direction order from the canonical start,
rather than the raw graph's orientation tie. All ten captured cleaned-chain cases
match final segment counts, endpoints, type, quadratic control points, legacy
lengths and start positions within 1e-5 height units. Original captures stay pinned.

## Bounded tasks and geometry records

Each active chain has a GPU continuation record. A 64-lane workgroup reduces
point errors, maxima and midpoint minima. Each dispatch processes at most 32
chains and 1024 continuation events per group, yielding to Qt afterward. Corner
and curve decisions occur in chain order. Merge selection examines at most 128
nodes per dispatch; path copies and output packing use bounded linear tiles.
Only compact progress/count/merge-status words return to Python after nonblocking
completion fences. No pixels, chains, vertices, or segments return in production.

Distance tests isolate every stationary root of the quadratic distance derivative
in monotonic cubic intervals, and include both endpoints. Degenerate quadratics
reduce to lines; repeated points and zero-length lines remain finite. Near-parallel
tangent intersections are rejected. A relative degeneracy threshold rejects
float-rounding artifacts at an exactly centered straight control point, allowing
the next center-out candidate as in the captured double-precision Java examples.

Fitting uses square-pixel coordinates internally. Retained geometry uses Java's
height-normalized Y-up metric: `(x+.5)/height`, `(y+.5)/height`. Review converts
X through width/height and converts top-left view bounds at its boundary.

| Buffer | Retained record |
| --- | --- |
| `fit_segments`, `line_segments` | 96 bytes: chain/start/end pixel indices and kind; P0/P2; P1, legacy length and start position; conservative bounds; maximum/squared-error-sum metadata; endpoint/authored flag slots |
| `fit_chains` | Four uints per raw-chain slot: straight offset/count and final offset/count; merged-away slots are zero |
| `line_vertices` | Four uints per capacity entry: greedy index, refined index, float bits of line length and start position |
| `line_counts` | Established vertex count per chain slot |
| `line_paths`, `line_pixels` | Present after a real merge: oriented chain descriptors and combined pixel stream, retaining raw graph records separately |

`metrics.x` is maximum point error and `metrics.y` is the sum of squared errors,
both in height units. Segment kind is 0 straight / 1 quadratic. Endpoint indices
refer to the oriented fitting path; a flag records loop reversal relative to raw
chains. The authored endpoint flag slots are currently zero: manual fitting-vertex
tools enter in step 6. Existing fitted vertices and their pixel references are
retained, rather than reconstructed from tessellated review guides.

## Invalidation, checkpoints and memory

The fit key includes graph provenance/revision, algorithm version, Line Tolerance,
Curve Preference and the fit work guard. A tolerance edit reuses the detector and
raw graph. A preference edit additionally retains the **same straight-line,
vertex and merged-path GPU objects**. Style/Use/downstream/output/view changes
leave all geometry intact. Shader programs are reused throughout fitting edits.

Draft fitting owns separate writable tasks and segment records. Shared completed
line/graph records are immutable. Apply/Cancel use the existing exact pinned
checkpoint mechanism; cancellation, allocation failure or a work-limit failure
publishes no partial geometry. The default fit guard is 262144 dispatches,
separate from graph cleanup's 16384. A failure retains the accepted drawing.

All fitting payload joins the existing 256 MiB account. For P ordered pixel
entries, C raw chain slots, L straight segments and S final segments, additional
retained fitting payload without merges is `16P + 20C + 96(L+S)` bytes, subject to
the existing tiny-buffer minimums. Scratch includes `96P + 80C`, scans and compact
status/owner records. Real merges add oriented path/pixel storage and retain old
submitted allocations until job completion. Many merges can therefore exhaust
the budget; the request fails visibly instead of truncating or mutating accepted
data. Large sparse/winding chains can be costly because legacy candidate searches
are exhaustive. No CPU fallback is introduced.

Compute needs eight SSBO bindings/blocks, existing 256-thread scan support, and
one vertex-stage SSBO for geometry review. These limits are checked explicitly.

## Validation and measured throughput

The **93-test suite and all five Qt smoke suites pass** on Windows / RTX 4090.
Eight fitting tests cover ten captured Java cases; independent double-precision
error/bounds checks on non-square corners, S paths and degeneracies; deterministic
refits; exact line reuse; directed/adjacent/closed merges; memory/work failures;
cancel checkpoints; and observed framebuffer guide positions. The >30000-pixel
winding graph regression also completes with fitting enabled. The generation
smoke visits every review stage, edits preference through actual Qt controls and
checks unchanged detector/straight-line resources and export isolation.

The [benchmark capture](step-4-benchmark.json) uses the existing detector fixture
as source, real compute work, one source upload and zero application image
readbacks. Run `python tools/benchmark_fitting.py` from `gpu-app/` to repeat it.

| Working grid | Initial generation | Tolerance refit | Preference-only refit | Initial peak payload |
| --- | ---: | ---: | ---: | ---: |
| 256² | 114 ms | 34 ms | 25 ms | 7.48 MiB |
| 512² | 368 ms | 131 ms | 95 ms | 29.75 MiB |

These are application throughput measurements using 64 dispatches per feed;
elapsed GPU queries include CPU feed gaps. The first case includes first-use
driver work. Qt submits two total batches per paint, so interactive completion
latency is longer. At 512² the default result has 201 chains, 437 straight fits
and 414 final segments, 393 quadratic; maximum point error is 1.440 pixels.
Tolerance 0.7 produces a demonstrated legacy fallback error of 1.385 pixels,
which the review status explicitly reports. Smaller Intel UHD 620 and Linux
validation remain untested; no measurements for them are implied.
