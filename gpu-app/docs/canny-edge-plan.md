# CannyEdge implementation plan

Status: steps 0–7 are implemented. See [step 1 results and memory review](canny/step-1.md),
[step 2 GPU raster Canny results](canny/step-2.md), [step 3 graph/visible generation](canny/step-3.md),
[step 4 GPU fitting and visible review](canny/step-4.md), and
[step 5 styled inverse sampling](canny/step-5.md), and
[step 6 editor, exact history and memory limits](canny/step-6.md), and
[step 7 drawing files and platform validation](canny/step-7.md).
Standalone drawing persistence is implemented. General project persistence remains separate work.
Step 3's integration now lives in a functional Canny Edge transform: node-owned
generation, applied pixel output, and graph review. See the
[transform integration addendum](canny/step-3.md#canny-transform-integration).
See the [milestone 0 review package](canny/README.md) for executable fixtures,
baseline images, control/editor contracts, and discrepancies requiring review.
The Java application remains the behavior reference and stays intact.

## Proposed scope and decisions for review

Implement CannyEdge as an **editable drawing generated from edges**, including
pixel editing, chain editing, straight/quadratic Bézier approximation, and styled
rendering. A raster edge detector alone is an intermediate milestone.

| Decision | Recommendation |
| --- | --- |
| Curve and editor scope | Reproduce the working pixel/chain tools and quadratic Béziers first. Free dragging of Bézier control points and cubic curves would be separate enhancements; they are not what the current Change Vertex tool does. |
| Regeneration and manual work | Generate into a draft; accept or cancel it. Never regenerate over an edited drawing automatically. Upstream changes mark its provenance stale; explicitly choose Regenerate or Keep current drawing before final export. Refit acts on the edited map, without rerunning detection. |
| Compatibility versus legacy defects | Preserve established visual behavior and controls. Implement complete hysteresis connectivity. Review examples of changes caused by legacy traversal/order defects before accepting those differences; do not add parallel legacy/corrected renderers. |
| Hardware | Require OpenGL 4.3 compute/SSBO support for Canny on Windows/Linux. Keep existing transforms usable on 3.3 hardware, with Canny clearly unavailable there. No CPU image-processing fallback. |
| Saving work | Include a versioned Save/Load Canny Drawing asset in the final milestone. General project persistence and automatic import of old Java projects remain separate work. |

These are proposed defaults, not decisions already made. In particular, review
the regeneration policy and the additional scope of saving drawings.

## What the existing code actually implements

The relevant live implementation is `perception/src/main/java/com/ownimage/perception/`.
The `pixelMap/immutable/` types and their services are used by CannyEdge; older
mutable classes and experiments should not become a second implementation.

| Area | Observed behavior and reference |
| --- | --- |
| Generate | `transform/CannyEdgeTransform.java` explicitly renders the upstream stack at a working size, then detects and approximates edges. Generation and pixel editing are separate dialogs. |
| Detector | `transform/cannyEdge/GenerateEdgesDialog.java` exposes Gaussian radius/width, low/high thresholds, and contrast normalization. Its preview is a movable region. Threshold UI values are divided by 100 before the detector applies its magnitude scaling. |
| GPU extent in Java | `CannyEdgeDetectorOpenCL.java` and its kernel offload nonmaximum suppression, while other major stages and graph processing remain on CPU. The new work is a GPU rewrite, not an OpenCL wrapper. |
| Topology | `PixelMapApproximationService.java` resets metadata, thins edges, identifies nodes, removes certain bridges/bristles/lone nodes, traces chains and loops, approximates lines/corners, merges chains, refines curves, and reconnects nodes. This cleanup materially changes the drawing. |
| Fitting | `PixelChainService.java` implements greedy straight approximation, corner refinement, chain merging, and several curve-refinement passes. Line Tolerance and Curve Preference affect different operations. They are not generic smoothing sliders. |
| Curves | `pixelMap/immutable/CurveSegment.java` and `pixelMap/segment/SegmentFactory.java` describe quadratic Béziers with endpoints P0/P2 and one control point P1. Rendering uses distance to the curve, not just a JavaFX path overlay. |
| Pixel editing | `transform/cannyEdge/epmd/EditPixelMapDialog.java` provides On, Off, Toggle, brush size for applicable tools, drag gap filling, and a line from the previous click. |
| Chain editing | The same editor deletes touched chains, keeps only a chosen chain, changes thickness class or color, resets/maps thickness classes, resets color, and adds/removes approximation vertices. It provides curve refinement, diagnostic copy, zoom/pan, edge/node/curve guides, and manual/automatic preview updates. |
| Style | `PixelMapTransformService.java` and `immutable/PixelChain.java` implement pixel visibility/color, line visibility/color/opacity, per-chain overrides, hidden/thin/medium/thick classes, length thresholds/equalization, end taper, shadow, and White Fade. |
| Undo and cancel | Pixel edits are grouped into undoable gestures. The editor has a local history and restores its opening state on Cancel. Accepting the editor becomes an outer undoable change. |

Specific compatibility questions to resolve with fixtures in milestone 0:

- The detector's recursive `follow()` returns after the first eligible neighbor.
  A branched weak edge connected to a strong edge can therefore be incomplete.
  The GPU algorithm must reach all connected eligible pixels.
- Topology cleanup mutates neighborhoods in traversal order. Simultaneous GPU
  deletion must not be assumed equivalent or allowed to break connectivity.
- `is360` does not establish one consistent border policy: pixel lookup can wrap
  X, while neighborhood checks reject out-of-bounds neighbors. Establish the
  observed detector, topology, editing, and final-sampling behavior separately.
- The tool named Approximate Curves Only currently invokes a whole-map refinement
  operation. Decide its visible scope explicitly instead of trusting its label.
- The renderer includes approximate curve lengths, mixed thickness scaling,
  unusual shadow handling, and arbitrary selection of overlapping candidates.
  Record their visible effects before replacing them with conventional strokes.
- Canny reads and then accumulates color through `TransformResult.setColor()`.
  Verify pixel/line/shadow/White Fade with downstream masks and partial alpha;
  a conventional overlay on a flattened upstream image may behave differently.

## Execution and data design

```mermaid
flowchart TD
    Source[Persistent source texture] --> Prefix[Evaluate upstream stack on GPU]
    Prefix --> Raster[Working-grid input and luminance]
    Raster --> Detector[Contrast / Gaussian / gradients / suppression]
    Detector --> Connectivity[Thresholds and converged hysteresis]
    Connectivity --> Draft[Draft edge map]
    Draft -->|Accept generation| Edited[Authored edge map and edit history]
    Commands[Pixel and chain edit commands] --> Edited
    Edited --> Graph[Cleanup, nodes, ordered chains and loops]
    Graph --> Fit[Straight and quadratic segments]
    Fit --> Index[GPU spatial index]
    Index --> Evaluate[Inverse-sampling stack evaluator]
    Edited --> Evaluate
    Style[Global and per-chain style] --> Evaluate
    Source --> Evaluate
    Evaluate --> Preview[Qt preview framebuffer]
    Evaluate --> Export[Final output framebuffer and PNG]
```

**Two separate products:** generation produces a drawing at a declared working
resolution; rendering samples that drawing at arbitrary final resolution.
Changing export dimensions, supersampling, zoom, or the selected tab must not
change the pixel map or refit its geometry. A lower-resolution generation preview
is a draft approximation, not the authoritative edited map.

**One context and execution path:** Python owns state, UI, file I/O, and dispatch.
Compute shaders own raster processing, connectivity, graph extraction, fitting,
and bulk edit operations. Fragment shaders evaluate final samples and style.
Use the current Qt GL context for all of this. Request a compute-capable context
at startup and inspect the actual negotiated version/limits; retain 3.3 operation
for existing transforms where necessary. ModernGL exposes compute shaders,
storage buffers, and image bindings, plus barriers between dependent passes.
See [ModernGL compute](https://moderngl.readthedocs.io/en/stable/reference/compute_shader.html)
and [memory barriers](https://moderngl.readthedocs.io/en/stable/reference/context.html#Context.memory_barrier).

**Resource ownership:** immutable node settings contain small values and stable
node/drawing identifiers. They do not contain Python copies of every edge or
chain. A context-owned Canny resource object holds textures, SSBOs, versions,
capacity limits, job state, and cached programs. Moving a node changes its upstream
dependency, not its identity. Duplicating a node must isolate subsequent edits.
Disabled nodes skip processing and preserve their drawing state.

**Coordinates and color:** retain top-left unit-square coordinates between
transforms and on screen. Adapt legacy Y-up formulas at the boundary. Fit and
measure geometry in the legacy height-normalized metric: one working pixel has
the same metric size in X and Y, even for a non-square map. Preserve pixel centers,
encoded-RGB arithmetic, premultiplied interpolation/averaging, and straight-alpha
PNG output. Document alpha-to-luminance and transparent-pixel behavior explicitly.
Test edge-border behavior separately from horizontal repeat in source sampling.

**Inverse sampling:** rasterize the upstream prefix only where the detector
requires a neighborhood input. Continue composing adjacent coordinate transforms
per final subsample. At Canny nodes, query retained geometry/edge data at the
current mapped coordinate and apply the verified accumulation rules. Do not bake
the styled curves into a source-sized texture and then stretch/filter it through
downstream transforms. Multiple Canny nodes form an acyclic dependency chain;
generating a later one may evaluate earlier accepted drawings.

**Responsiveness:** execute bounded batches on the context-owning UI thread,
yield between batches, and coalesce control events. Long chains need continuation
state rather than unbounded work in one invocation. Use correct barriers and
nonblocking completion checks; compact progress/count/pick results may return
to Python. Avoid routine `finish()` and per-frame full-map readbacks. Every job
carries a generation token so cancelled or outdated results cannot replace newer
state. Keep the last accepted result while a draft is computing.

Preview continues to use Qt's actual framebuffer and dimensions, including DPR;
never substitute framebuffer zero. The editor should reuse the existing GL view
in an editing mode, with additional panels, rather than create another image copy.
See [Qt framebuffer/context guidance](https://doc.qt.io/qtforpython-6/PySide6/QtOpenGLWidgets/QOpenGLWidget.html).

## Cache and invalidation contract

Cache keys include source content generation, the effective upstream prefix,
working dimensions/sampling policy, relevant parameters, algorithm version, and
the accepted edit/geometry revision. Downstream nodes are not dependencies of
edge generation. Cache identities use node IDs, not mutable stack indices.

| Change | Required work | Must remain reusable |
| --- | --- | --- |
| Source replacement, upstream value/Use/topology change, or working-size change | Invalidate dependent generation caches and mark the drawing's provenance stale | Preserve accepted authored drawing/history until explicitly replaced |
| Contrast option | Luminance remap onward | Upstream working-grid input |
| Gaussian radius/width | Convolution/gradients onward | Working input, luminance/contrast |
| Low/high thresholds | Classification, connectivity, draft topology/fitting | Blur, gradients, suppressed magnitudes |
| Pixel On/Off/Toggle | Apply command, update affected connectivity/graph and fits | Detector intermediates and unrelated graph components |
| Add/remove fitting vertex | Refit affected chain span and update its index | Raster detector and unaffected chains |
| Line Tolerance | Reapproximate/refine edited chains | Detector, authored edge map, graph connectivity |
| Curve Preference / Refit | Curve refinement and index updates | Detector, edge map and established chain ordering |
| Length thresholds/equalization | GPU class assignment/reductions | Connectivity and fitted positions |
| Global color/opacity, visibility, end taper, width, shadow, White Fade | Small style updates; index query bounds may change | All detector and fitted-geometry buffers |
| Per-chain color/thickness | Update selected style records | All fitted coordinates and unrelated records |
| Downstream transform, preview size/tab/scope, export size/samples | Evaluate final samples | All Canny generation and geometry |

The dependency graph invalidates generated data automatically; it does not silently
discard authored work. On stale provenance, Regenerate builds a replacement draft.
Keep current drawing explicitly retains the authored asset with its original
generation metadata. Export uses the user's resolved choice, never a hidden refit.
Cancelled/failed generation leaves the previous asset intact.

GPU pixel edits can affect an entire connected component, well outside the brush
rectangle. Rebuild the old/new affected components when a chain splits or merges;
do not assume a fixed local halo is sufficient. Keep unrelated IDs/styles stable.
Define deterministic inheritance for split/merged chains and show unresolved
style or vertex mappings rather than silently dropping them. Recommended behavior:
preserve explicitly inserted fitting vertices as authored constraints during
Refit; Reset approximation is the explicit way to discard those constraints.

Use count/scan/fill allocation for variable-length chains, segments, and spatial
bins. Check capacities before writes. Set a GPU memory budget, retain authored
data, and evict recomputable intermediates first. Report unsupported working sizes
or allocation failure instead of truncating the drawing. Undo uses bounded GPU
deltas/checkpoints with a stated history budget, not a full map copy per stroke.

## Milestones and acceptance gates

Each milestone is a separate reviewable change. Intermediate diagnostic views do
not make an unfinished Canny transform appear complete in the public picker.
Useful review surfaces enter the main application as soon as their algorithms
work. Canny Edge now owns Generate Edges, pixel output and stage/chain review;
step 4 adds fitted-line/curve inspection, step 5 extends the transform with styled geometry,
step 6 adds editing, and step 7 completes persistence and remaining integration.

### 0. Capture the contract and representative examples

- Inventory live controls, defaults, units, menu actions, and actual edit behavior.
  Capture the generation/editor workflow in the running Java application.
- Use checked-in `NY2.transform` and its test-resource copy, additional saved
  examples, and small synthetic maps. Add a test-only fixture exporter/harness
  outside the production Java application if necessary; no Java runtime dependency
  enters the new app.
- Record stage outputs: luminance, gradients/suppression, raw edges, cleaned map,
  nodes, ordered chains/loops, vertices/segments, and final styled images.
- Define numeric tolerances and classify mismatches as intended compatibility,
  a demonstrated legacy defect, or an unresolved design decision. A GPU rewrite
  must not quietly replace the legacy cleanup/fitting rules with generic ones.

**Review gate:** feature checklist, baseline images, and a short discrepancy list,
including branched hysteresis, borders, overlapping colors, and alpha composition.

### 1. Add the first neighborhood stage and resource ownership

- Add capability/limit checks for compute shaders, image formats, storage-buffer
  bindings/sizes, and workgroup limits. Verify the current pinned library versions.
- Extend the renderer just enough to evaluate an upstream stack prefix into a
  cached working-grid GPU texture; implement the first real luminance/blur pass.
  Keep existing coordinate-only stacks on their current composed path.
- Introduce Canny resource ownership, stage revisions, bounded dispatch, cancellation,
  and counters. Preserve correct Qt FBO restoration and cleanup on context loss.
- Measure working memory and GPU time on the available RTX 4090; establish a
  smaller OpenGL 4.3 device test target for Windows/Linux validation.

**Acceptance:** one persistent source upload; upstream changes invalidate only
dependencies; resize/style/downstream changes do not regenerate input; no preview
image readback; the existing GPU/UI suites pass. Review measured memory limits
before selecting the supported working sizes.

### 2. Implement complete GPU raster Canny

- Implement the legacy luminance rounding and optional histogram/remap on GPU.
  Preserve the actual normalization mapping; do not assume a standard equalizer
  produces the same values.
- Implement Gaussian and derivative kernels, separable convolution, gradients,
  interpolated nonmaximum suppression, and magnitude scaling with explicit borders.
  Small kernel-coefficient preparation on CPU is acceptable; pixel evaluation stays
  on GPU. A library Sobel substitute is not a formula-equivalent port.
- Classify strong/weak candidates and resolve connectivity to convergence.
  Start with a GPU worklist/frontier or component-labeling approach, proven on
  branches and long winding paths. GPU queues/compaction require explicit overflow
  handling. A pass limit can yield/cancel/report failure, never report partial
  connectivity as success.
- Provide an internal GPU diagnostic view for each stage and draft generation
  progress/cancel. Region previews need convolution halos and an explicit warning
  in the design that connectivity may reach outside the region. Accepted full-map
  generation always resolves full-map connectivity.

**Acceptance:** stage fixtures within agreed tolerance; complete branched/long-path
connectivity; empty/solid/noisy/tiny images and boundary thresholds handled;
threshold edits reuse gradients/suppression; cancellation publishes no partial map.

### 3. Build the GPU pixel graph and ordered chains

- Put Generate Edges inside each Canny Edge transform now, using the existing preview/context;
  expose raw/cleaned pixels, nodes, components and colored ordered chains for
  review, with generation progress/cancel and exact opening-checkpoint restore.
  Applied cleaned pixels must compose with downstream maps and normal PNG export.
- Implement the audited thinning, node classification, bridge/bristle cleanup,
  lone-node handling, chain extraction, loop detection, and node adjacency.
  Fit-dependent chain merging follows in milestone 4. Separate detector output
  from the cleaned/authored map.
- Resolve mutation conflicts deterministically. Validate connectivity and the
  effect of ordered legacy cleanup before choosing parallel scheduling; an
  independent-set schedule or ordered GPU worklist needs its own fixture proof.
- Compact active pixels/nodes, assign deterministic IDs, and build adjacency,
  chain ranges, and ordered pixel indices using GPU scans/traversal/list ranking
  as appropriate. Handle pure loops with a canonical start/direction, junctions,
  diagonals, short chains, and isolated pixels explicitly.
- Keep original/edited map revisions and GPU metadata sufficient to identify
  components affected by subsequent edits.

**Acceptance:** structural invariants and fixtures for T/X junctions, diagonal
touches, loops, close parallel lines, seam/border cases, and disconnected regions;
no omitted or duplicate graph edges except documented cleanup; repeatable output
independent of dispatch timing. No full-map CPU tracing.

### 4. Fit straight segments and quadratic Béziers on GPU

- Add fitted-line/curve inspection to the existing main-app Edges review as soon
  as those outputs work; keep chain/vertex/control-polygon comparisons visible.
- Port greedy line approximation, corner refinement, merge/refinement criteria,
  and Line Tolerance/Curve Preference behavior from executable services.
- Use explicit GPU tasks and reductions for candidate errors, split decisions,
  tangents/control points, and output compaction. Resolve conflicting adjacent
  refinements in a deterministic order; do not fit a chain independently at each
  pixel. Resume long tasks across bounded dispatches.
- Retain endpoints, quadratic control points, chain/segment IDs, lengths/start
  positions, authored fitting vertices, and conservative bounds in GPU buffers.
  Match legacy length/taper conventions first; a more accurate arc length would
  be a separately reviewed visual change.
- Handle zero-length segments, nearly straight quadratics, repeated points,
  near-parallel tangents, and invalid candidates without NaNs or silent omissions.

**Acceptance:** straight/corner/arc/S-shaped/loop fixtures; error measurements on
sampled source chains; non-default tolerance/preference examples; deterministic
refits; geometry stays reusable across all style changes. Review the drawing
quality against Java before building the complete editor around it.

### 5. Render styled geometry inside inverse sampling

- Extend the existing Canny transform's pixel evaluator with fitted styled geometry;
  keep generation/review integrated and do not defer visible use to step 7.
- Build a GPU spatial index over segment bounds. At each mapped output subsample,
  inspect nearby candidates and calculate distance to lines/quadratic Béziers.
  Evaluate valid stationary points and endpoints robustly; handle degenerate
  quadratics as lines. Compare against an independent high-precision test oracle.
- Keep the index independent of stroke width: expand the query by the current
  maximum width/taper/shadow extent. Handle large segments and crowded bins without
  fixed candidate truncation. Benchmark pathological overlap cases.
- Apply pixel display, global/per-chain color, opacity, hidden/thin/medium/thick
  classes, length defaults/equalization, end shapes and percent/pixel taper lengths,
  shadows, and White Fade with the audited alpha/order rules. Establish a stable
  overlap rule if legacy arbitrary candidate order cannot give reproducible results.
- Preserve supersampling at final resolution, full-stack export, selected-node
  Before/After views, bypass, repeated Canny nodes, and arbitrary downstream maps.
  Guides and picks are editor-only and excluded from exported pixels.

**Acceptance:** visibly smooth close-up curves and high-resolution exports with
no working-grid stair steps; non-square thickness/taper fixtures; alpha/mask/order
and shadow fixtures; stable geometry on color/width edits; downstream Rotate/Polar
does not refit or rasterize curves into a low-resolution intermediate.

### 6. Implement the pixel and chain editor

- Reuse the GL preview in a dedicated node-local editing mode. Provide zoom/pan,
  pixel grid at useful zoom, edge/node/vertex/segment/control-polygon overlays,
  cursor radius, hover/selection, and clear pixel-versus-curve display switches.
  Draw dense guides on GPU; Qt may draw sparse text/controls and selected handles.
- GPU picking returns only a small pixel/chain/vertex ID result, tagged by revision.
  Brush commands carry coordinates/radius/operation; they do not download the map.
  Fill gaps between mouse events and deduplicate Toggle visits within a gesture.
- Implement On/Off/Toggle, line-to-previous-click, applicable brush sizes, delete
  touched chains, keep-only-this-chain, color override/reset, thickness assignment,
  reset/remap, and add/remove fitting vertices. Resolve multi-chain junction picks
  deliberately rather than choosing an arbitrary chain.
- Apply pixel commands to the authored map and rebuild only affected components
  and dependent fits. Chain style commands update records only. Show brush feedback
  immediately; provide automatic or explicit curve update while ensuring accepted
  edits/export cannot use stale geometry.
- One undo entry per gesture; local Undo/Redo; Escape cancels a gesture; Cancel
  restores the editor's opening state; Apply creates one outer undoable change.
  Include refits and regeneration replacement in the same ownership/history model.
- Retain a diagnostic copy action for a selected chain, with a compact documented
  payload instead of Java source generation. Bulk extraction is explicit, not a
  per-frame inspection path. Free Bézier-handle dragging remains out of this scope.

**Acceptance:** real Qt mouse/keyboard smoke tests for every action, modifiers,
undo/redo, cancel/apply, zoom/pan/DPR, rapid strokes, component split/merge, style
inheritance, refit constraints, and outdated pick results. Unrelated components
and detector buffers remain untouched; editor presentation never enters export.

### 7. Save drawings and complete integration/validation

- Implement versioned Canny drawing assets with working dimensions, origin/metric,
  generation provenance and algorithm version, detector/fit/style settings,
  authored map, vertex constraints, chain overrides, and geometry/identity data
  needed for lossless reopening. Do not serialize raw GL handles or caches.
- Save/load may transfer authored payloads explicitly for file I/O; Python writes
  opaque data without iterating image pixels. This is separate from the no-readback
  interactive path. Reopen must not require rerunning Canny or losing edits.
- Complete remaining picker/editor integration only for supported capabilities,
  move/duplicate/remove/reset/Use semantics, stale-generation UI, resource cleanup,
  memory-limit messages, and README/platform updates. Reset parameters and discard
  drawing must be distinct actions.
- Run the existing unit/GPU/orientation/UI/overlay suites plus new Canny suites.
  Record Windows and Linux hardware/driver results. A missing real GPU is a test
  failure to resolve, not a reason to silently skip coverage.

**Acceptance:** save/reopen preserves the edited drawing and rendered output;
preview/export agree at matched samples; existing transforms regress neither
visually nor in resource behavior; all new controls work; large/cancelled/failed
jobs retain the last valid drawing and release temporary resources.

## Validation and performance evidence

Use three complementary references: captured Java outputs, small readable graph
fixtures, and independent mathematical/visual tests. Formula translations alone
can repeat origin, alpha, and distance mistakes. Test-only CPU oracles and fixture
readbacks are permitted; the application never imports those algorithms.

Extend existing transfer/build counters with per-stage runs, uploaded/read bytes
by purpose, GPU allocated/high-water bytes, edited ranges/components, compaction
counts, convergence status, and GPU timings. Assertions should demonstrate that
color edits do not redetect/refit, threshold edits do not reblur, downstream edits
do not regenerate, and a brush edit does not rewrite unrelated geometry.

Benchmark clean and noisy maps at approximately 1, 4, and 16 megapixels where the
memory budget permits, and record active pixel/chain/segment counts. Include one
very long chain, dense intersections, many tiny components, wide strokes, two
Canny nodes, and non-square maps. Separate generation time, first render, steady
preview, brush feedback, refit, undo, export, and save/load costs.

Proposed interaction targets on the initial reference hardware are under 50 ms
for visible brush feedback, under 100 ms for a style response, and at least 30 fps
for a warmed typical preview. These are provisional acceptance targets, not
measured claims or promises for every map/device. Establish generation/export
budgets after milestones 1–3, when realistic topology and memory costs are known.

The largest uncertainty is deterministic GPU topology cleanup and incremental
reconstruction, followed by curve-refinement cost and dense spatial queries.
Review those at milestones 0/3/4/5 before expanding editor scope. Schedule estimates
should follow those measurements rather than treating this as one shader task.

## Suggested review sequence

1. Review the five scope decisions at the beginning and the compatibility questions.
2. Approve the milestone order and whether standalone drawing persistence belongs
   in this effort.
3. After approval, implement milestone 0 first and return its concrete examples
   and discrepancy decisions for review before committing to the GPU algorithms.

No renderer, Java source, dependency, or application behavior was changed to
prepare this plan.
