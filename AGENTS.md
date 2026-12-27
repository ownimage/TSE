# Through Strange Eyes / Perception

## Project and existing implementation

This is Keith Hart's image transformation application. Images and transforms use
unit-square coordinates: x and y range from 0 to 1. A sequence of controls on the
left changes the function used to sample the source image. Output resolution and
oversampling are independent of source resolution.

The original application is a Java 11 Maven reactor:

- `framework/`: controls, JavaFX views, persistence, job queues, image/color and
  math utilities. It is a custom application framework, not the new renderer.
- `perception/`: the image application. Entry point:
  `com.ownimage.perception.view.javafx.app.FXPerception`.
- `imageOrganizer/`: a separate image-organizing application.
- `src-imageOrganizer/` and `test-JavaFX-src/`: older sources/prototypes outside
  the main Maven module source layout. Do not copy these into the new application.
- `gpu-app/`: the clean Python/Qt/OpenGL replacement described below. It has no
  runtime dependency on the Java modules.

Important reference files under `perception/src/main/java/com/ownimage/perception/`:

- `transformSequence/TransformSequence.java`: available transforms, ordering,
  duplication and persistence; starts with `ImageLoadTransform`.
- `transform/BaseTransform.java`, `transform/ITransform.java`: controls,
  previews, per-sample transformation contract.
- `render/RenderService.java`: processes the last transform first, then follows
  previous transforms back to image loading. This is inverse sampling; blindly
  applying texture filters in the UI's list order would change its semantics.
- `render/BaseBatchEngine.java`: centered N-by-N subpixel sample positions.
- `render/JTPBatchEngine.java`, `render/JTPTransformAction.java` and
  `BaseTransform.transform(batch)`: CPU execution, including parallel streams.
- `render/OpenCLBatchEngine.java`: an empty subclass, not a completed GPU backend.
- `transform/cannyEdge/CannyEdgeDetectorOpenCL.java` and
  `CannyEdgeDetectorOpenCLKernel.java`: Aparapi nonmaximum-suppression pass;
  convolution/gradients, recursive hysteresis and other operations remain on the
  CPU, arrays return to Java, and the kernel is disposed. The factory chooses
  CPU/OpenCL implementations using properties. Do not infer GPU execution from
  class names or from requesting an Aparapi device.
- `transform/CannyEdgeTransform.java`, `pixelMap/`, `pixelMap/services/`: Canny
  also means editable chains, straight/curved segment approximation and styled
  line rendering, not merely a raster edge mask. Preserve this distinction in
  migration planning and validation.

Registered transforms: Border, CannyEdge, CircleMask, Crop, LayerCake, Output,
Polar, RuleOfThirds, Rotate, QuadSpace, SoftSquarePolar, SquarePolar,
VariableStretch3, Woodcut; ImageLoad is the source.

The old tree contains unfinished experiments and abandoned paths. Use executable
formulas and saved examples as behavior references. Do not port its render-engine
selection, placeholder classes, custom control framework, or obsolete prototypes.
Leave the Java application intact until replacement features have been validated.

## Language and rendering recommendation

Use **Python + PySide6 + ModernGL + GLSL** for the replacement. Python handles UI,
file decoding/encoding, document state and GPU dispatch. Shaders perform image
sampling, coordinate transformations, color/mask operations and supersampling.
Python's speed is not the limiting factor when it never iterates image pixels.
Qt's `QOpenGLWidget` lets preview rendering stay in the same graphics API/context
as processing, avoiding full-image readback for every control event.

Java remains technically viable: LWJGL supplies OpenGL/OpenCL bindings. It would
still require the same GLSL rewrite and explicit resource ownership, plus a
decision about embedding GL in the UI. There is little rendering code to preserve
in the incomplete legacy OpenCL engine. Qt offers the more direct clean start for
this control-heavy application. GPU architecture, rather than language choice,
provides the performance improvement. Do not introduce CUDA-only dependencies.

First slice requires desktop OpenGL 3.3 and uses fragment shaders. Future Canny
chain/segment work should use OpenGL 4.3 compute shaders and SSBOs in the same
context; check capabilities explicitly when implementing those features. Current
3.3 support does not promise that those future features will run on a 3.3 device.
Target Windows/Linux for the full compute pipeline; native macOS OpenGL stops
short of 4.3 and would need a separately designed backend. Do not add a dormant
backend or pretend a CPU fallback satisfies the GPU requirement.

References checked during the initial rewrite:

- https://doc.qt.io/qtforpython-6/PySide6/QtOpenGLWidgets/QOpenGLWidget.html
- https://doc.qt.io/qtforpython-6/PySide6/QtGui/QOpenGLContext.html
- https://www.lwjgl.org/

## GPU architecture and migration rules

1. Decode an opened image once and upload one RGBA texture. Keep it alive until
   replacement/close. CPU file I/O, EXIF orientation and byte layout conversion
   are allowed; CPU application of image transforms is not.
2. Keep control state separate from resource state. Updating a scalar should
   write that uniform (or a small dirty buffer range), not recreate a shader,
   upload an image, rebuild every node, or copy a Canny map. Qt can coalesce
   continuous control events into the next paint.
3. Preserve inverse-sampling semantics. Compose adjacent coordinate transforms
   into a shader function; evaluate the function for every output subsample.
   Do not rasterize each coordinate transform into a source-sized texture: that
   introduces repeated filtering and loses resolution independence. Shader
   structure changes only when topology/type changes; values remain parameters.
   Validate masks, alpha composition, early termination and out-of-bounds colors
   against the Java implementation before generalizing composition.
4. Use explicit raster/geometry barriers for neighborhood operations. Cache Canny
   intermediates (blur, gradient, suppressed magnitude, connectivity, geometry)
   as GPU textures/buffers. Cache keys must include input content, required
   upstream state, working resolution, and parameters that affect that stage.
   A downstream rotate/style change must leave unrelated edge buffers intact;
   a genuine upstream change must invalidate dependent stages. Threshold changes
   should reuse blur/gradients; line color changes should reuse all geometry.
5. Port Canny blur, gradient, nonmaximum suppression and hysteresis to GPU passes.
   Hysteresis requires connectivity to convergence, not one local threshold pass.
   Plan GPU connected-component/chain extraction, reductions/compaction and
   straight/curve approximation separately. These are substantial algorithms,
   not solved by uploading Java object graphs. Retain GPU segment buffers for
   styled rendering; update only edited ranges. A compact completion/status
   readback is acceptable if needed; full edge-map readback each frame is not.
6. Split transforms by behavior after reading their actual formulas: coordinate
   maps (e.g. Rotate/Crop/Polar variants), color/mask evaluators (e.g. Border/
   CircleMask), neighborhood or geometry stages (Canny and any dependencies in
   Woodcut), and output settings. RuleOfThirds/LayerCake/QuadSpace/stretch behavior
   must be validated rather than guessed from names. No placeholder nodes in UI.
7. Preview draws directly into Qt's current framebuffer; never bind framebuffer
   zero as a substitute. Respect its current dimensions/device pixel ratio and
   recreate no source resources on a window resize. Own and release resources in
   their GL context. Avoid routine `finish()` or synchronous readback in preview.
8. Export evaluates N-by-N centered samples per final pixel and averages on GPU.
   N=4 means 16 samples, not a 4x larger saved image. Read back only the final
   output for encoding. For future large exports, implement tiled rendering with
   global sample coordinates and neighborhood halos, then asynchronous readback.
9. Be explicit about coordinate origin, sample centers, wrapping, interpolation,
   alpha and color space. Current contract: top-left origin, bilinear interpolation,
   horizontal repeat, vertical clamp, premultiplied-alpha interpolation/averaging,
   straight-alpha PNG output. Current RGB arithmetic is in encoded image values;
   ICC conversion, linear-light filtering and HDR are future work.
   Legacy height parameters use 0 at the bottom and 1 at the top. Java
   PictureType.getColor/setColor reverse rows; JavaFX GrafittiImp draws y as 1-y.
   Convert image coordinates into/out of those formulas at EACH node boundary,
   and apply the same convention to guides/drags. Do not feed top-left Y directly
   into the original Y-up formulas or fix only the overlay positions.
10. Keep one real execution path. No skeleton GPU engines, commented-out legacy
    alternatives, silent CPU transform fallbacks or speculative backend factories.
    Add abstractions only when an implemented second feature needs them.

Suggested next milestones: implement cache ownership/invalidation at the first
real neighborhood stage and GPU raster Canny (now completed); then GPU chains/curves
and style rendering. Add document persistence once the new transform model is stable.

Step 1 of `gpu-app/docs/canny-edge-plan.md` is now implemented internally in
`tse_gpu/neighborhood.py`, `gl_compute.py` and the two `canny_*.glsl` compute shaders.
It renders an upstream prefix once to a working RGBA8 texture, then computes Java
luminance and independent X/Y Gaussian convolutions in R32F. It is not full Canny
and adds no picker node. Stable node IDs own accepted/pending resources; cache keys
include source generation, effective upstream state, working size/sampling, and
Gaussian parameters. Gaussian changes reuse input/luminance, including completed
stages of pending jobs. Qt advances two 256x256 tiles per paint in its same context,
restores its actual FBO/viewport, and polls completion fences without waiting.
Cancelled work retires behind fences and cannot publish stale results. The 256 MiB
payload budget includes accepted, pending and retired textures/64-byte kernel SSBOs;
failure preserves accepted data. Cleanup runs with the owner context current.
The widget probes for 4.3 before display, preserving 3.3 for existing transforms.
Actual format, image, SSBO and dispatch limits gate compute. There is no CPU fallback.
See `gpu-app/docs/canny/step-1.md` for measured memory/timing and the untested smaller
Intel UHD 620 Windows/Linux validation target. Run `tests.smoke_neighborhood` in
addition to existing suites when changing this ownership/dispatch path.

Step 2 adds `tse_gpu/raster_canny.py` and complete GPU raster Canny: Java luminance
rounding, optional histogram/remap, Gaussian derivatives, interpolated NMS, threshold
classification and full eight-neighbor hysteresis to convergence. Atomic monotone
root hooking/compression uses fixed per-pixel SSBO records, bounded tiles and root
walks, nonblocking fences, and a four-byte changed-flag read per complete round.
No pixel maps are read back by generation/preview. A round guard fails without
publishing partial connectivity. Zero magnitude remains background even at zero
thresholds; histogram products avoid Java's signed overflow. Threshold edits reuse
blur/gradient/suppression; normalization and radius edits invalidate only dependents.
Cancellation/failure retains accepted data. Extra RG32F/R32UI/SSBO limits are checked.
`python -m tse_gpu.canny_diagnostics [image]` runs an internal Qt workbench for every
raster/histogram stage, progress and Cancel. Region controls display a crop of the
full-grid result; neighborhoods and connectivity always include the whole grid.
The 256 MiB budget includes accepted/pending/retired work. Full retained stages cost
40N+2048 bytes; initial generation 48N+2192; threshold replacement 56N+2192; Gaussian
replacement 76N+2192; complete upstream replacement 88N+4240. At 2048² initial and
threshold-only generation fit, but Gaussian/upstream replacements exceed the budget.
See `gpu-app/docs/canny/step-2.md` and its benchmark capture. Run the 73-test suite
and all four smoke tests, including `tests.smoke_canny`. Windows RTX 4090 passed;
smaller Intel UHD 620 and Linux remain untested. Graph cleanup, ordered chains,
Bézier fitting, styling, editing and persistence are later work; no Canny picker
node is exposed yet. Original Java sources/dependencies/milestone 0 fixtures remain
unchanged. A separate `canny-raster-solid.json` fixture captures the demonstrated
28 corner-border candidates on bright 83x71 solids; preserve these legacy bounds.

Step 3 adds `tse_gpu/pixel_graph.py`, graph compute shaders and node-owned
Generate Edges controls inside the Canny Edge transform. Its Canny graph tab uses the same Preview, source
texture and GL context for raw, constructed, thinned, cleaned, node/loop,
component and colored chain views. Generation samples only the node's upstream stack;
applied cleaned-pixel output is evaluated per final subsample in normal preview/export.
Useful features must enter this main review UI as they become available: fitted
line/curve review in step 4, styled geometry sampling in step 5, tools in
step 6, persistence/remaining integration in step 7. Do not postpone visible work.

GPU cleanup preserves ordered setEdge construction and recursive thinning using
a checked continuation stack, max 4096 events/dispatch. Node transitions, bridges,
bristles and lone-node rules follow the audited Java stages; deterministic bucket
priority/X-major ties match all ten captured topology cases. Do not silently
substitute simultaneous deletion or a generic skeletonizer. GPU hierarchical
scans count/compact pixels, nodes, seeds, chain ranges and indices before exact
allocations; bounded 128-pixel trace tasks write canonically oriented chains and
closed loops. Component labels converge; loops get one canonical start node.
Residual non-degree-two interiors become explicit structural nodes. Direct
node-node contacts remain in pixel adjacency/components and are reported, but
are excluded from chains as in Java's >2-pixel rule. Node/chain CSR is retained.
Stable component/chain endpoint-direction keys are separate from compact IDs.

The legacy pseudo-immutable collections inherit `ImmutableNode`: a shared locked
mutable master moves through undo/redo links to materialize exact prior versions.
Preserve the exact checkpoint guarantee across pixel map, nodes, chains, indices
and associated settings; regenerated approximations are not undo. Current
GraphResult checkpoints pin completed GPU records by reference, and drafts write
separate resources. Cancel and restore changes accepted versions with zero payload
copies/graph dispatches. Tests branch and restore all bytes/identities/revisions,
including across source replacement. Future brush history still needs bounded GPU
deltas/checkpoints and copy-on-write ranges; do not mutate a pinned version.

Graph allocations share the neighborhood 256 MiB budget, including pins and retired
work. Retained diagnostic textures cost 80N+2048 bytes, plus compact records. Initial
graph scratch adds about 32N plus active worklists, sort/trace and scan storage.
2048² graph generation exceeds this default; UI starts at 512². Dense-noise ordered
cleanup is costly (about 6.4 s/1024² in warm throughput on RTX 4090); Qt's two-total-
batches-per-paint scheduling adds latency. See `gpu-app/docs/canny/step-3.md` and
the benchmark capture. Every resumed dispatch rebinds all resources/uniforms, since
preview and other jobs share the context. Check 256-thread workgroups and seven
compute SSBO bindings/blocks. Production reads compact statuses/counts only.
Run the 85-test suite and five smoke tests, including `tests.smoke_generate_edges`.
Original Java sources, dependencies and captured fixtures remain unchanged.

Canny Edge is now a functional pixel-output transform in the picker. Generate
Edges, graph review, Keep current drawing and Discard drawing live in its selected
controls; the Canny menu/Ctrl+E acts only on the selected Canny node. Do not put
generation back in a standalone/global drawing workflow. Every node has its own
stable drawing ID and immutable GraphSettings. Reset preserves those and Use;
style controls reset separately from explicit drawing discard. Applied assets
are pinned independently from private graph drafts: Apply commits, Cancel restores
the exact opening checkpoint, and neither pending nor completed drafts enter
normal preview/export. Source/upstream changes retain assets and mark provenance
stale; export requires Generate Edges or explicit Keep current drawing. Downstream
edits do not redetect. Keep retains original generation metadata and acknowledges
current input separately. Pixel/background RGBA each contribute once; transparent
background overlays upstream content. Curves, White Fade, line styles and editing
remain subsequent work. Do not claim complete styled Canny compatibility.

Renderer dependency keys include applied upstream Canny revisions and styles.
Neighborhood jobs pin those exact versions and bind them throughout all input
tiles; later commits must not create mixed-version working grids. Tiny empty-map
binding is four bytes, independent of the one persistent source texture. Check
fragment sampler capacity before compilation. The six new transform tests cover
independent pixel/alpha composition, orientation, supersampling, repeated nodes,
uniform-only style/Use edits, source retention/stale choice and frozen upstream
bindings. The Qt generation smoke covers the actual node-owned workflow.

## Implemented GPU features and verification

`gpu-app/tse_gpu/app.py`: PySide6 window, source/transform/output panels, open image,
centered 1×1 square GPU preview, output width/height, supersampling and PNG save.
Preview always maps the whole image domain into a square, independent of source
aspect ratio, crop bounds and the chosen export dimensions.
Before/After tabs share this GL widget/context and source texture. Default scope
compares the selected node's input/output stack prefixes; Whole stack compares
the source/final result. Export always evaluates the complete stack without UI
guides, regardless of the displayed tab/scope/selection.
`transform_controls.py`: alphabetical type picker, add, select, move up/down,
remove and reset; picker items store the transform type as data, so display order
is independent of the registry/editor order. Each stack row has a Use checkbox
and an (off) suffix when bypassed. Settings and Use state survive moves; resetting
parameter values preserves Use. Off nodes remain editable, with their guides
hidden and Before/After rendering identically for that selected node.
Each node retains independent values; repeated types and empty stacks are supported.
`numeric_control.py`: per-parameter Slider/Number switch with synchronized values,
slider readouts and shared bounds. Editor switching changes only UI presentation.
`overlay_controls.py`: small vector guide geometry and parameter drag mapping,
with Crop input-space handles, Border/CircleMask output-space handles, rotation
and polar seams, LayerCake cutoff, QuadSpace dividers, split input/output stretch
anchors/regions, and RuleOfThirds input anchors/crop edges plus output thirds.
`overlay_canvas.py`: transparent Qt vector overlay, hit testing, atomic edits,
bound-constrained dragging and Escape cancellation. It never processes image
pixels. Dashed reference guides are not draggable; non-geometric parameters stay
in the left panel. Whole-stack guides are hidden unless the selected node's local
coordinates match that view (first node Before / last node After).
`transforms.py`: immutable state and parameter descriptions for Wrap, Crop,
Border, CircleMask, Rotate, Polar, SquarePolar, SoftSquarePolar, LayerCake,
QuadSpace, VariableStretch3, RuleOfThirds and Canny Edge, independent of Qt/GL resources.
The base `Parameters.enabled` flag is keyword-only to preserve positional
constructors. It is a per-node boolean uniform guarding the whole shader block,
including mask colors and coordinate conversion. Toggling Use writes one uniform
without shader rebuilds or source transfers; preview and export use the same flag.
`color_control.py`: RGBA picker. `output_settings.py`: all twelve legacy output
presets, physical dimensions converted using DPI, alongside custom pixel sizes,
original size, last saved size and PNG DPI metadata in the output panel.

`gpu-app/tse_gpu/renderer.py`, `shader_nodes.py` and `shaders/`: one persistent source texture,
up to eight cached shader/VAO combinations keyed by topology, shared by preview
and export, with separate cached uniform values per program, GPU bilinear
sampling and supersampling. Horizontal wrap is exactly the horizontal
wrap branch of legacy `RotateTransform.linearRotate`: `x = mod1(x + offset)`.
Crop implements the legacy affine rectangle formula. Its UI uses top-left
rectangle bounds, with the Java bounds adapted as bottomJava=1-bottomUI and
topJava=1-topUI. Border uses the same explicit bounds adaptation.
Defaults select 0.1–0.9 on both axes; bounds cannot cross. Stacks are listed from
source to output and sampled in reverse. Coordinates compose per subsample before
source sampling; no intermediate rasterization occurs. Shaders rebuild only when
the sequence of node types changes, with parameter values kept in uniforms.
`Y_UP_TRANSFORMS` in `transforms.py` identifies Rotate, Polar, SquarePolar,
SoftSquarePolar, LayerCake, VariableStretch3 and RuleOfThirds. `shader_node`
conjugates each of these formulas by uv.y=1-uv.y, preserving top-left image
coordinates between nodes. `overlay_controls` reflects their native guides and
mouse positions accordingly. Height controls increase upward: stretch cutoff .9
is 10% below the top; high/highest lie above low/lowest. RuleOfThirds' cached
geometry stays in Y-up coordinates, with P/Q below R/S. Its tl/tr are top edges.
Positive point rotation now produces clockwise image rotation as the preset
names promise; polar zero angle is at the top, increasing clockwise, with radius
zero sampling the source bottom. Crop/Border's adapted top-left bounds, X-only
Wrap/QuadSpace and symmetric CircleMask keep their previous orientation.
Rotate supports point/linear modes, free and fixed quarter turns, Extend and OOB
color. The remaining requested coordinate/mask transforms are now implemented
from their executable Java formulas. Border remaps the interior; masks accumulate
premultiplied layers in reverse stack order as TransformResult.setRGBA does.
Opaque samples terminate early, partially transparent samples continue upstream.
CircleMask preserves the legacy /256 RGB quantization and alpha replacement in
the blend ring. Polar/SquarePolar centers have explicit finite source coordinates;
SoftSquarePolar's exact center/edge singularities use its wrapped-origin result.
RuleOfThirds includes quadrilateral crop and SSpline, not a grid overlay. Its four
corners and four mapped anchors are prepared in `control_geometry.py` and cached
on the immutable node; splines and all pixel evaluation execute on GPU. Anchor
edits invalidate this preparation (the Java cache could retain stale anchors).
Invalid/collapsed crop geometry and singular stretch bounds are rejected by the
model/UI. Parameter edits never rebuild shaders; changed small geometry vectors
are written only when needed.
Woodcut and CannyEdge's fitting/styled evaluator/editor integration remain deferred.
Raster/graph Canny is implemented with main-app generation/review as described above. Project persistence
is not implemented. Do not describe this as a
complete port of the entire Java application's UI/features.

Export allocates an output-sized FBO and reads it once; it does not upload the
source again. No intermediate oversampled image is allocated. Preview makes no
application-level image readback. The renderer exposes upload/readback/uniform
write counts plus shader-build counts for regression checks. They count application
operations, not driver-internal transfers. A control edit at stable viewport size writes one
float uniform for wrap or one four-float bounds uniform for crop. Preview/export
switching also updates sampling/output uniforms.
Preview reads Qt's actual framebuffer attachment dimensions, including fractional
device scale; do not substitute Python's round(width*DPR), which can differ by one
pixel from Qt's rounding.

Run instructions and limits are in `gpu-app/README.md`. Dependencies are pinned
in `gpu-app/requirements.txt`; keep `.venv`, caches and test output untracked.
Run from `gpu-app/`:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m tests.smoke_ui
.\.venv\Scripts\python.exe -m tests.smoke_overlays
```

These require a real GL context. The 45 automated tests verify control-guide spaces
and drag constraints, shader-cache reuse/eviction, identity/orientation, wrap direction,
periodicity, crop bounds/orientation, inverse stack order, repeated types, empty
stacks, composition without intermediate filtering, PNG byte roundtrip, alpha
interpolation, supersampling, viewport origin, source replacement, invalid sizes
and transfer/uniform/shader-build counts. Test-only scalar translations of the
Java formulas validate every transform, non-default parameters, alpha/mask order,
rotation presets, skewed RuleOfThirds geometry and its spline branches. The
application never imports these CPU references. Output presets are also checked.
Bypass tests cover all types, including masks, single-uniform toggles, resource
reuse and preview/export behavior. UI smoke tests actual checkboxes, alphabetical
picker/type mapping, off-state editing/moving/reset/re-enable, hidden guides, and
an all-bypassed PNG matching the source. Query GL errors with the Qt context
current; export releases that context before returning to PNG encoding.
`test_orientation.py` adds nine independent screen-space fixtures (vertical
ramps, clockwise corner colors, polar cardinal/radius positions, asymmetric
Crop/Border bounds, RuleOfThirds anchors and upward-increasing guides/drags).
Do not rely only on formula translations: the earlier formula oracle shared
the application's missing Y-origin conversion and failed to catch reflections.
The UI smoke test uses the actual Qt GL
context, exercises add/move/remove/reset, selection and independent values, bounds,
slider/number switching without state or GPU writes, empty stacks, renders and saves
output with DPI, edits every node's numeric/boolean/color/preset controls, verifies
output presets, original/last saved size, square preview in wide/tall windows, and
checks GL errors. Its explicit
screenshot readback is test-only. Do not silently skip GPU tests when GPU setup fails.
The overlay smoke test performs actual Qt mouse drags for all supported handle
types, verifies selected/whole-stack views, full-stack export with guides excluded,
Escape cancellation, selection changes, resize/DPR mapping and transfer counts.
It also verifies height drag direction and a near-top stretch cutoff.

Initial validation used Python 3.14 and NVIDIA GeForce RTX 4090 on Windows.
The original Java Perception application was subsequently built and launched on
this Windows workspace using local Temurin Java 11 and IntelliJ's Maven 3.9.9.
The existing scripts are `build.cmd` / `build.sh` (`mvn clean install -DskipTests
-T 4C`) and `perception/run.cmd` (offline Maven exec:java for FXPerception).
The full reactor fails because the separate imageOrganizer module requests
framework 0.1-SNAPSHOT while framework is 0.0.1-SNAPSHOT. Perception/framework
build successfully by adding `--projects perception --also-make` to MAVEN_ARGS;
the original scripts and Java sources were not changed. Tests are skipped by the
existing build script (test sources do compile).

Ignored, workspace-local setup is in `.java-tools/`: `env.ps1` sets Java/Maven
PATH, a local Maven repository/settings mirror and process-local Java user.home
for JavaFX's native cache. `build-original.ps1` invokes the existing build.cmd
with the Perception scope; `run-original.ps1` invokes perception/run.cmd in its
required working directory. JavaFX 11 needs this writable native cache when run
in the workspace sandbox. The exec plugin was cached online once before using
the existing offline run command. Build output: perception/target/FXPerception.jar;
build log: .java-tools/build-perception.log. No system Java/PATH settings changed.

Step 4 now implements GPU straight/corner approximation, deterministic degree-two
chain merging and quadratic Bézier fitting in `tse_gpu/curve_fitting.py` and
`canny_graph_fit*.glsl`. Generate Edges exposes Line Tolerance (working pixels),
Curve Preference, fitted curves/vertices, curves over chains, control polygons
and straight fits in the same main Canny graph preview/context. Apply retains
geometry; normal preview/export still evaluates cleaned pixels. Styled geometry
sampling/indexing is step 5; manual vertex tools and persistence remain later.
Do not describe diagnostic tessellation as the completed styled evaluator.

Fitting follows the active Java greedy/corner/approximateCurvesOnly path, including
legacy first-span fallback and control-polygon lengths/start positions. The review
reports maximum source-chain error and identifies tolerance-exceeding fallbacks.
Closed fitting paths use Java neighbor-direction order. Degree-two merges preserve
established vertices and actually orient both inputs; Java's unused oriented
temporaries are an explicit correction covered separately from the pinned captures.
Each compute group has 64 lanes and at most 1024 continuation events; dispatches
handle at most 32 chains. Count/scan/fill compacts output; production reads only
compact statuses/counts. The separate fit guard is 262144 dispatches. Eight compute
SSBO bindings/blocks and one vertex-stage SSBO are explicitly required for fitting
and its visible review. All payload shares the existing 256 MiB budget.

Tolerance edits reuse raster/raw graph resources. Preference edits additionally
reuse the exact retained line/vertex/merged-path objects. Shared records stay
immutable; drafts, cancellation, failure and pinned checkpoint restore preserve
accepted geometry and metadata. No source/image/geometry readback is introduced.
See `gpu-app/docs/canny/step-4.md` and its benchmark capture for layouts, measured
RTX 4090 results, legacy details and the still-untested Intel UHD 620/Linux targets.
Run the 93-test suite and all five smoke suites when changing fitting/integration.
Eight fitting tests cover Java captures, independent errors/bounds and non-square
guides, directed/closed merges, degeneracies, cache reuse, cancellation and guards;
the node-owned generation smoke also exercises all fitting views and preference edits.

Step 5 now renders styled straight/quadratic geometry inside inverse sampling.
`geometry_index.py` and `canny_geometry_index.glsl` build a Morton-sorted,
width-independent GPU BVH with bounded count/sort/scan/reduction passes. Stackless
fragment traversal uses successor and priority bounds, without fixed candidate
truncation. `canny_sample_math.glsl` evaluates endpoints and every stationary
distance root in double arithmetic. Preserve height-normalized geometry/radii,
legacy control-polygon lengths, per-subsample evaluation and downstream composition.
Do not bake styled curves into a working-size raster.

Main Canny controls have Lines/Lengths/Ends/Shadow/Pixels/Chain tabs. New nodes show
lines with pixels off; global RGBA/opacity/radii, strict length classes, GPU-derived
equalization presets, legacy taper, thick-chain shadows and White Fade are live in
normal preview/export. The Chain selector reads one 32-byte record on selection/
accepted-revision changes. Overrides use stable component/start/direction keys;
global values are uniforms. Unshared sparse edits write changed 32-byte records.
`canny_style.py` pins style versions with upstream graph bindings; editing a pinned
version copies only the small sparse override buffer on GPU and retires submitted
old versions behind fences. Scalar edits never copy/rebuild the graph or index.
Source/prefix dependency keys include overrides and applied geometry revisions.

D3/D4/D8 are explicitly resolved for this evaluator: pixels, one deterministic
line hit, one thick-chain shadow hit, White Fade and background contribute once
in that order. Lowest retained chain slot/segment ID wins overlaps. Queries use
actual working-height radii, correcting /1000/swap/double-multiplier lookup defects.
Do not reintroduce captured double accumulation or HashSet/findAny selection.
The three pinned quadratic PNGs differ at 158/79/92 Square/Straight/Curved pixels;
each changed subsample is independently explained by the legacy undersized query,
with no blanket image-percentage exception. Original Java/captures remain intact.

Styled Canny requires three fragment SSBOs per node, in addition to existing
compute/vertex checks; stack capacity is checked before compilation. Plain stacks
remain GLSL 3.3, Canny stacks GLSL 4.3, with no CPU fallback. The index, sparse style
versions and pins share the 256 MiB asset budget. Reset preserves drawing/generation
and clears styles; Discard also clears chain overrides. Pixel/chain/vertex editing,
picking/history and persistence remain steps 6–7. See `gpu-app/docs/canny/step-5.md`
and its real RTX 4090 benchmark. Smaller Intel UHD 620/Linux remain untested.
Run 102 tests and all six Qt smoke suites, including `tests.smoke_styled_canny`.

Step 6 adds the node-local **Edit pixels and chains…** mode on the existing
preview/context. `editor*.py`, `drawing_editor.py` and the editor compute/guide
shaders implement GPU On/Off/Toggle/capsule/line tools, explicit junction picks,
delete/keep, chain color/class/reset/remap, authored vertex constraints, zoom/pan,
GPU guides and local/outer history. The accepted drawing remains separate from
the private workspace; Apply publishes one outer change and Cancel retains the
opening asset. Authored refits use the authored map, never detector regeneration.

Preserve the exact checkpoint guarantee and sparse memory behavior. Pixel undo
uses 32 bytes per changed map/constraint pixel and 16 per changed derived-cache
cell. Normal automatic gestures store no full-map or dirty-bitmap snapshots.
Manual dirty batches retain small bitmaps only when needed. The Python component
directory is a persistent tree with explicit reference release: copy search
paths, not the entire component dictionary. Unrelated GPU components share
immutable records. Refit only affected components; keep detector buffers intact.

This is not a literal port of the Java locked mutable master. Changed connected
components retain replacement geometry banks, plus a new top-level component
index, in a fixed 16 MiB shared arena. Do not claim all derived data is delta
compressed or that single-pixel edits have constant cost. Local delta/bitmap
history has a 32 MiB / 64-entry cap; oldest entries retire when the arena needs
space, with visible UI reporting. Pinned accepted/outer records cannot be
overwritten. Fail safely if a component cannot fit. Apply makes one final 20N-byte
map/cache/constraint snapshot, not one snapshot per gesture. Outer drawing history
retains up to sixteen changes by reference. All payload shares the 256 MiB budget.
Drain frozen upstream bindings before releasing the editor arena/fences.

Twenty endpoint toggles on a 1024² two-line map retained 1,280 bytes of sparse
deltas and 995,056 bytes of arena records, with zero per-gesture map snapshots.
See `gpu-app/docs/canny/step-6.md` and its benchmark for limits and throughput;
Qt latency targets have not been established. Dense single components can exceed
the editor arena; 2048²/4096² graph generation already exceeds the shared budget.
Run 114 tests and all seven real-Qt smoke suites, including `tests.smoke_editor`.
Windows RTX 4090 passed; Intel UHD 620 and Linux remain untested. System clipboard
access is unavailable in the test environment; explicit diagnostic text/save
fallback is verified. Drawing/project persistence remains milestone 7.

Step 7 implements standalone `.tsecanny` Save/Load in each node's controls and
Canny menu, plus Duplicate for implemented transforms. `drawing_file.py` owns
versioned/bounded ZIP metadata and opaque payload I/O. Files retain authored maps,
constraints, structural/geometry identities, component banks, detector/fit/style
settings and source/prefix provenance. They exclude source images, GL handles,
detector intermediates, undo history and disposable spatial indices. Loading uses
GPU relocation and the existing index passes; never redetect, retrace or refit to
reopen an asset. Do not add CPU pixel iteration to persistence. Keep stores a
separate portable input acknowledgement without rewriting generation provenance.

Loading publishes only a completed version, creates one outer Undo change, and
preserves target node identity/Use. Saving atomically replaces the destination.
Failed validation/allocation/index restoration preserves accepted data. File
payload/JSON limits are 256/4 MiB; GPU budget and 16 MiB arena/pin limits still apply.
Save/Load are explicit synchronous file operations. Loaded drawings expose retained
graph/fit review only; detector diagnostics need Generate. Refit routes to the
authored editor. Duplicate shares immutable records with independent node IDs and
controls. Reset styles and Discard drawing remain separate. Removal also releases
drawings that never opened a generation dialog. General project persistence,
Java-project import and free Bézier handles remain separate work.

Linux WSLg/Mesa D3D12 validation exposed corruption of component stores into the
fitting shader's shared Task struct. Lane zero now mutates private continuation
state and publishes whole shared vectors per event boundary. Preserve this bounded
publication protocol; the captured fitting tests verify unchanged decisions.
The 34k-pixel winding-path test has a 90-second deadline after measured 20.4 s
Windows / 37.0 s WSLg completion with equal fitting dispatch counts. Production
guards/invariants are unchanged. Ctrl+Y works alongside native Linux Redo.
Each Qt preview wraps its actual current context through `moderngl.init_context`,
avoiding GLX detection for a second Wayland/EGL widget.
See `gpu-app/docs/canny/step-7.md`, its benchmark and platform validation record.
Run 119 tests and all eight Qt smoke suites, including `tests.smoke_drawing_files`,
when changing persistence/integration. WSLg's NVIDIA D3D12 results are distinct
from native NVIDIA Linux-driver coverage; Intel UHD 620 remains a validation target.
