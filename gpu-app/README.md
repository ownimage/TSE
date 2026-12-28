# Through Strange Eyes — GPU application

A clean PySide6 application with GLSL rendering. The Java application remains in
the parent project; this app does not call its renderers.

CannyEdge planning and behavior capture are in the
[milestone 0 review package](docs/canny/README.md). It includes original Java
baselines and a test-only exporter. **Canny Edge** is available in the transform
picker with generated pixels, fitted-geometry review, and analytic styled curve
output, a node-local pixel/chain/vertex editor, and versioned standalone drawing files.
Transform stacks can be saved separately from images, including accepted Canny
drawings. Complete projects with embedded source images remain separate work.
Steps 1–2 implement the internal GPU raster detector, complete hysteresis, and
cached resource lifecycle. See the [raster implementation and memory review](docs/canny/step-2.md).
The internal stage viewer runs with
`python -m tse_gpu.canny_diagnostics path/to/image.png` (OpenGL 4.3 required).
Step 3 adds GPU cleanup, compact pixel graphs and ordered chains, and makes them
visible through each **Canny Edge** node's **Generate Edges…** controls and
right-hand review view. Applied pixels participate in preview and PNG export.
See the [graph implementation, checkpoint and performance report](docs/canny/step-3.md).
Step 4 adds GPU straight/corner approximation, chain merging and quadratic Béziers,
with Line Tolerance, Curve Preference and four geometry review views in that same
workflow. See the [fitting implementation and measurements](docs/canny/step-4.md).
Step 5 evaluates styled lines and quadratic Béziers inside inverse sampling using
a GPU spatial hierarchy. Its **Lines / Ends / Shadow / Pixels / Chain**
controls affect normal preview and PNG export. See the
[styled sampling, compatibility and performance report](docs/canny/step-5.md).
Step 6 adds **Edit pixels and chains…**, zoom/pan, GPU brushes/picks, vertex
constraints, exact local/outer Undo/Redo and bounded sparse history. See the
[editor and memory report](docs/canny/step-6.md) for connected-component costs
and measured limits.

## Run on Windows

Requires Python 3.14 (the version tested here), a hardware OpenGL 3.3 driver and a
desktop session. The local `.venv` is already set up in this workspace. Run from
the repository root:

```cmd
gpu-app\run.cmd
```

For a fresh checkout:

```powershell
cd gpu-app
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m tse_gpu
```

On Linux, use `.venv/bin/python` instead of `.venv\Scripts\python.exe`.

## Use

1. Open an image (Ctrl+O). PNG, JPEG, TIFF, BMP and WebP are supported by Pillow.
2. Choose a transform in the alphabetical picker and click **Add**.
   New transforms go at the end of the stack. You can add any type repeatedly.
   Select a row to edit its controls, use **Up / Down** to reorder it, or **Remove**
   to delete it. Each row keeps its own settings when moved or selected again.
   Removing every row shows the original image. **Reset selected transform**
   restores that row's parameter defaults.
   Each stack row has a **Use** checkbox: uncheck it to bypass the transform,
   keeping its position and settings. Off rows are marked **(off)** and can still
   be edited or moved. Reset preserves the Use setting. Checking the row again
   restores its effect in both preview and export.
   Each numeric parameter has a small slider/spinner icon button, using the
   original Java artwork, to switch its editor. Values
   and limits are shared between both modes; sliders show a numeric readout.
3. Select a row to edit its parameters. Color buttons open an RGBA picker;
   alpha controls opacity. Checkboxes and rotation presets are also per node.
   The list reads from source at the top to output at the bottom. Sampling walks
   backwards, matching the Java application: `[Wrap, Crop]` samples
   `Wrap(Crop(output_coordinate))`. Swapping these rows gives a different image.
4. Set custom pixel dimensions or choose an output preset. A4/A3 and the
   1000×500 mm preset use DPI to calculate dimensions; pixel presets retain their
   pixel dimensions. **Original size** restores source dimensions; **Last saved
   size** restores the last successful PNG export dimensions in this session.
   Set supersampling: 4 per axis evaluates 16 samples per final pixel.
5. Save PNG (Ctrl+Shift+S). Transparency is preserved; the preview checkerboard
   is excluded from output. PNG files include the chosen DPI metadata.

Add **Canny Edge** from the transform picker and click **Generate Edges…** in
its controls (or Canny → Generate Edges / Ctrl+E while that node is selected).
Generation samples only that node's upstream stack. Use **Apply** to commit the
drawing: fitted styled curves appear in After and PNG export. Pixel color,
background RGBA and Show pixels are live controls; a transparent background
overlays the upstream image.

**Generate Edges…** temporarily replaces the center controls with a two-stage
panel. It opens on **raw Canny edges**, with Gaussian radius, kernel width, low/high
thresholds and contrast normalization. All numeric controls have the same
slider/spinner switch as other transforms, including integer sizes and kernel
width. Switching editors preserves values and does not regenerate edges.

The **whole input image** stays visible at its usual display size. Working
width/height set the eventual detection grid and do not resize or crop the input
display; **Use source dimensions** selects the source image's resolution. A simple
outline over the input shows the preview window. Drag the outline, click elsewhere
in the input to center it there, drag the output to pan, or change **Preview X / Y**.
**Maximum preview side** bounds the work (512 pixels by default); smaller values
make tuning faster.

The raw output shows **one working-grid pixel per physical display pixel**,
including on HiDPI screens. **Fill output preview** enlarges those same pixels to
fill the right-hand output area using nearest-neighbor display scaling. It does
not change the window, detection resolution, retained edge pixels or export.

Only the visible crop plus a Gaussian/gradient margin is detected during tuning.
It has its own cache and never runs cleanup, chain extraction or fitting. Crop
normalization and connectivity can differ from the full grid. **Continue to
mapping and fitting** runs the detector over the entire working grid, then cleanup,
chains and fitting. Full generation still has the documented 256 MiB GPU budget;
a small preview does not remove full-drawing size limits. Detector edits return
to raw tuning; fitting edits reuse the full-grid detector/graph. **Back to raw edge
tuning** lets you revisit the first stage. **Apply** or **Cancel and restore**
returns the normal center controls. Drafts stay out of normal preview/export, and
Cancel retains the exact accepted drawing.

Use **Review pixels, chains and curves** to open an existing drawing directly at
the mapping/fitting stage, with raw/cleaned
pixels, nodes, loops, components, ordered chains and fitted geometry on the right.
The mapping panel adds Line Tolerance in working pixels and Curve Preference.
Its Review stage selector offers fitted curves/vertices, curves over chains,
quadratic control polygons, and straight fits/vertices. Amber means straight,
mint quadratic, red vertex, and violet control point/polygon. Fit controls reuse
the detector and graph; preference-only changes also reuse straight fits. The
status reports counts and maximum source-chain error, including legacy fallbacks
that exceed the requested tolerance.
Graph review is independent of the normal image output.

New Canny nodes show fitted lines with pixels off. **Lines** pairs Long length
with Long thickness, Medium length with Medium thickness, then Short length
with Short thickness. These retain the existing working-pixel values. The same
tab contains length distribution, visibility, colour and opacity; there are no
separate radius rows or Lengths tab. Lengths use strict pixel-count thresholds
or a cumulative-length distribution preset.
**Ends** selects constant, linear or quadratic taper, its percent/pixel extent,
and the endpoint radius fraction. Only the selected percent or pixel length is
shown; Off hides both length rows. **Shadow** queries thick-class chains with
native Y-up offsets and a radius multiplier. **Pixels** includes pixel display,
White Fade and background RGBA. **Chain** selects a retained chain ID and applies
a thickness or RGBA override; From length and clearing Override line color reset
those overrides. They follow stable chain keys, and Reset selected transform
resets all styles while retaining the drawing. Discard also clears chain overrides.
Global styles are uniforms; per-chain edits update small sparse records. Neither
refits geometry or rebuilds its index. Stroke queries use actual radius and a
deterministic first-chain/first-segment overlap rule; the step 5 report documents
the corrected legacy candidate-search and alpha defects.

After applying a drawing, choose **Edit pixels and chains…**. Wheel zooms;
middle-drag or Space+drag pans. The tools include pixels, lines, chain styles,
delete/keep and vertices, with visible review/progress/memory. Escape cancels a
gesture. Apply makes one outer drawing change (Canny menu / Ctrl+Z and Ctrl+Y);
Cancel retains the opening drawing. Sparse history avoids per-toggle map copies.
Affected geometry uses a bounded 16 MiB arena; large components can shorten
retained undo history. With automatic curve updates off, click Update curves
before chain editing or Apply.

Each Canny node owns its drawing and generation settings. **Cancel draft** stops
generation; **Cancel and restore** restores the exact opening checkpoint.
Drafts never enter normal preview/export before Apply. Upstream/source changes
retain the drawing and mark it stale: choose **Generate Edges** or **Keep current
drawing** before export. Downstream changes, colors, preview size and output
settings do not regenerate edges. Reset preserves drawing identity, generation
settings and Use; **Discard drawing** clears it explicitly. Until generation is
applied, a Canny node passes its input through except for an explicitly set White Fade. Generation defaults to 512²;
2048² graph work exceeds the normal 256 MiB budget. Fitted geometry and its spatial
index remain retained across style, view, downstream and output-size changes.
Normal preview/export evaluates the actual lines/quadratics per final subsample,
with optional generated pixels and pixel/chain/vertex editing.

## Files and properties

**File → Recent files** remembers the last twenty successfully opened images
across sessions. **File → Save / Save As** writes a rendered PNG; Save reuses
the previous export path. Images are decoded and uploaded once per open.

**Transform → Open / Save / Save As** reads and writes `.tsetransform` files.
They contain the ordered stack, values, Use flags, output dimensions/DPI/sampling
and accepted Canny drawings, including authored edits and chain styles. Source
images, private drafts and undo history are excluded. Reopening restores retained
geometry and rebuilds disposable GPU indices without redetection or refitting.
Files are bounded/versioned ZIP archives; saving replaces the destination
atomically. A failed transform load keeps the previous stack and accepted drawings.
These files use the GPU application's format; Java transform files are not imported.
Automatic loading uses only `.tseproperties` and `.tsetransform`; Java
`.properties` and `.transform` files beside an image are left untouched.

**Properties → Edit** opens Defaults, Sizes, Colours and Transforms tabs.
Defaults controls
directory properties and automatic transform loading. Sizes sets output defaults;
Colours sets guide colours and defaults for new out-of-bounds/Canny colours;
Transforms sets new Canny working-size and fitting defaults. Existing node values
and drawings retain their settings. Changes apply with OK; Cancel discards them.
Properties has Open, Save, Save As, Save Default, Load Default and Reset to System
Default actions. Properties use the separate `.tseproperties` JSON format.

Opening an image starts with an empty stack. With directory properties enabled,
the app applies `default.tseproperties` from the image folder followed by an
image-specific file such as `photo.tseproperties`. If the resulting properties
enable automatic transforms, `photo.tsetransform` is loaded when present.
Global saved defaults and recent-file history live in the ignored
`gpu-app/.user-settings/` directory. An image open does not carry the previous
image's stack into the next image.

Run `python -m tests.smoke_workspace` for the real Qt menus, dual preview,
recent-file restart, property application and Canny stack roundtrip checks,
including an injected failure while staging a second drawing.

## Before / After and image controls

**Before** appears on the left, the control stack in the middle, and **After**
on the right. Both images are visible together. Before includes all earlier
transforms; After includes the selected transform and all earlier ones. Select
the last row to view the final result. An empty stack shows the source on both sides.
When the selected transform is off, its Before and After images are identical
and its guides are hidden. The hint identifies the off state.

**Show controls** displays guides for the selected transform in its local input
or output space. Solid colored lines and circular handles can be dragged; dashed
lines are reference guides. Dragging updates the same numeric/slider parameters,
with the same precision and validation. **Escape** restores the values at the
start of the current drag. Guides align with the centered unit square, including
after resize and at fractional display scales.

| Transform | Before controls | After controls |
| --- | --- | --- |
| Crop | Rectangle edges, corners, and center handle to move the whole crop | — |
| Border | — | Interior rectangle edges, corners, and move handle |
| Circle Mask | — | Diameter and inner blend circles, with separate handles |
| Horizontal wrap / linear Rotate | Source offset line | Output seam line (inverse offset) |
| Point Rotate | — | Free rotation handle and source-boundary outline |
| Polar / Square Polar | Rotation offset line | Radial rotation seam; Polar also shows its circle boundary |
| Soft Square Polar | Rotation seam | — |
| Layer Cake | — | Layer cutoff line |
| Quad Space | Four source divider lines | Fixed quarter guides |
| Variable Stretch | Low/high source anchors and cutoff | Lowest/highest output breakpoints; center, width and blend boundaries when width restriction is enabled |
| Rule of Thirds | P/Q/R/S anchors and eight crop-edge endpoint handles | Fixed thirds grid |

Fixed rotation presets show reference guides; choose Free to drag the angle.
Controls such as power, spline gradient, colors and boolean options remain in
the middle panel. Input-space handles are on Before; output-space handles are
on After. Both sides edit the same selected transform.

**Save PNG always exports the complete stack without guides**, regardless of the
selected row. Both views use one GL widget/context and the same source texture;
there is no source upload or image readback on selection changes or drags.
Up to eight shader/VAO combinations are cached by topology,
so revisiting a warmed Before/After view reuses its program and uniform cache.
The Use checkbox updates one boolean uniform; it bypasses both coordinate maps
and mask/color evaluation without rebuilding the shader or uploading the source.

## Implemented transforms

| Transform | Behavior and controls |
| --- | --- |
| Horizontal wrap | Legacy Rotate's linear branch: `x = (x + offset) mod 1`. 0.25 moves content left by a quarter. New image stacks start empty unless automatically loaded. |
| Crop | Maps the selected left/top/right/bottom rectangle over the whole output. Defaults to the central 80%; 0/0/1/1 selects the whole input. |
| Border | Fits the input inside the selected rectangle and paints the surrounding border with an RGBA color. |
| Canny Edge | GPU detection, cleanup, ordered chains, fits and a spatial hierarchy. Node-owned Generate Edges includes graph/geometry review. Apply enables analytic styled lines/quadratics, taper, length classes, thick-chain shadows, White Fade and per-chain overrides, with optional pixel output. |
| Circle Mask | Colored circular surround, with legacy diameter and blend behavior. The blend ring transitions into the color; it is not just a transparent raster mask. |
| Rotate | Point rotation or horizontal wrap, free turns or quarter-turn presets, Extend scaling, and an out-of-bounds RGBA color. Positive point rotation is clockwise on screen. Initially uses point rotation. |
| Polar | Circular polar sampling with rotation and outside-circle color. Zero angle starts at the top and advances clockwise; radius samples from source bottom towards source top. |
| Square Polar | Polar sampling with radius normalized to the square boundary; rotation in degrees and out-of-bounds color. |
| Soft Square Polar | Legacy reciprocal-distance mapping with rotation and power controls. |
| Layer Cake | Two vertically mapped layers with cutoff height, top-layer mirror/half-turn and half-width options. |
| Quad Space | Four equal output quarters mapped between four sorted source dividers, wrapping the last interval. |
| Variable Stretch | Piecewise quadratic/linear vertical stretch, cutoff and four vertical anchors; optional horizontal restriction, wrap-aware center, width and smooth blend. |
| Rule of Thirds | Four editable P/Q/R/S points, eight crop-edge controls, the legacy quadrilateral mapping and gradient-controlled S splines. |

Image sampling, mouse positions and exported rows use top-left coordinates.
**Height controls retain the original application's convention: 0 at the bottom,
1 at the top.** Variable Stretch's cutoff, high/low and highest/lowest, Layer
Cake's cutoff, and Rule of Thirds' Y controls follow this rule. For example,
cutoff 0.9 is 10% below the top. Dragging a height guide upward increases its
number. Rule of Thirds' P/Q are the lower pair, R/S the upper pair; its top-edge
controls are high Y values. The relevant panels explain this convention.

Crop and Border already expose top-left rectangle bounds: top is a distance from
the top, bottom a distance from the top to the lower edge. Those adapted bounds
keep their existing meaning. Wrap and Quad Space only remap X; Circle Mask is
vertically symmetric.

The legacy renderer's `PictureType.getColor/setColor` reverse rows, and its JavaFX
guides use screen Y = 1 − height. Each affected GLSL node converts top-left input
to legacy Y-up coordinates and converts its source coordinate back afterwards.
The same conversion is applied to guides and reversed for drags. This preserves
upright images and the correct behavior of mixed transform stacks, instead of
only moving the lines while leaving a reflected transform underneath.

P/Q/R/S must remain ordered inside a convex crop. Invalid or singular edits
restore the last valid value and display the constraint. Stretch bounds avoid
zero-size linear systems.

Masks accumulate colors from the last node backwards using premultiplied alpha,
as `TransformResult.setRGBA` does. Opaque samples stop early; partially transparent
layers continue sampling earlier nodes. Circle Mask retains Java's /256 RGB
quantization and replacement alpha in its blend ring. Polar centers have explicit
finite source coordinates; Soft Square Polar's exact center/edge singularities
use the legacy wrapped-origin result instead of propagating NaNs. The polar
centers sample the bottom source row (legacy radius zero).

The preview always scales the complete result into a centered 1×1 square,
including rectangular source images and cropped regions. Width and height are
independent export controls, so their ratio determines the saved image's shape.
Preview uses one sample/pixel at viewport resolution; supersampled export may
look smoother. Sampling, wrap, interpolation, alpha averaging and preview
compositing all execute in the shader. Image decoding/encoding and EXIF orientation
handling execute on CPU. This version uses encoded RGB values, without ICC color
management or linear-light conversion; files are rendered as 8-bit RGBA.

Opening uploads the source once. Editing a wrap offset updates one float uniform;
editing a crop bound updates its four-float bounds uniform. These edits reuse
the shader, VAO and texture. Stack type/order changes rebuild the composed shader
only when its sequence of types changes. All coordinate transforms execute per
subsample before a single source lookup, without intermediate image filtering.
Rule of Thirds prepares only four crop corners and four anchors on CPU, cached
with its immutable control state; spline and image evaluation remain on GPU.
Changing its gradient updates one float uniform; geometry edits update only
changed small vectors. No application path iterates over image pixels on CPU.
Preview draws directly to Qt's framebuffer. Export creates an output-sized GPU
target and reads back only the finished RGBA image. No source upload occurs on export,
resize or control changes. See the root `AGENTS.md` for the plan for persistent
Canny buffers, stage-specific invalidation and the remaining transforms.

## Validation

From this directory:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m tests.smoke_ui
.\.venv\Scripts\python.exe -m tests.smoke_overlays
.\.venv\Scripts\python.exe -m tests.smoke_neighborhood
.\.venv\Scripts\python.exe -m tests.smoke_canny
.\.venv\Scripts\python.exe -m tests.smoke_generate_edges
.\.venv\Scripts\python.exe -m tests.smoke_styled_canny
.\.venv\Scripts\python.exe -m tests.smoke_editor
.\.venv\Scripts\python.exe -m tests.smoke_drawing_files
```

The existing transform tests cover control-space geometry/drag constraints and execute
real GL shaders, including comparisons against test-only scalar translations of
the executable Java formulas. They cover
every node, non-default parameters, quarter-turn direction, skewed Rule of Thirds
crops, both spline branches, alpha composition, inverse stack order, supersampling,
repeated types, empty stacks, singular controls and resource/uniform counts.
They also check bypassing every node type, including masks, preview/export
agreement and single-uniform Use toggles without shader rebuilds or uploads.
The independent CPU reference is never imported by application code.
Nine screen-space orientation tests use independently specified top/bottom
ramps, clockwise corner colors, polar cardinal positions, asymmetric crop/border
bounds and Rule of Thirds anchors. These check the row-origin conversion around
the formulas; formula-only comparisons previously shared the wrong input origin.

The UI smoke test edits every numeric, boolean, preset and color control, adds and
removes all types, checks slider/number switching and validation, exports PNG with
DPI, exercises output presets and verifies the square preview in wide and tall
windows at fractional display scale. It writes generated files and UI captures to
the ignored `.test-output/` directory. These tests passed on an NVIDIA RTX 4090 /
Windows. The overlay smoke test sends actual Qt mouse gestures for every supported
handle type, verifies simultaneous selected input/output comparison, resizing, Escape,
selection changes, shader reuse, transfer counts and guide-free full-stack export.
It checks upward-increasing height drags and a near-top stretch cutoff explicitly.
Its explicit framebuffer captures are test-only. No Java runtime/Maven build was
used for these checks.
The UI smoke also checks alphabetical picker-to-type mapping, actual row-checkbox
clicks, off-state editing/reordering/reset/re-enable, hidden guides and an
all-bypassed PNG export matching the source.

The full suite now has 123 tests, including four transform/property file tests,
five drawing persistence tests, ten GPU editor tests, two persistent-directory tests and eight captured Canny contract tests,
nine real-GL neighborhood tests, eleven raster Canny tests, six graph tests and
six Canny transform integration tests, eight fitting tests and nine styled-sampling tests.
`smoke_neighborhood` checks the Qt 4.3 context,
asynchronous tile scheduling, cache reuse, cancellation, FBO restoration and cleanup.
Its explicit texture reads are test-only. See the step 1 report for benchmark and
smaller-device validation instructions. `smoke_canny` checks the internal viewer,
every diagnostic stage, coalesced edits, cache reuse, region display, cancellation
during connectivity, and cleanup. The step 2 report records full-raster benchmarks
and replacement-memory limits.
`smoke_generate_edges` adds Canny through the picker and exercises node-owned
generation, Apply/export, private drafts, every graph view, two independent nodes,
prefix scope, threshold reuse, exact checkpoint restore, stale-input choice,
move/reset/Use/discard/removal and resource cleanup. The graph tests compare ten Java topology
captures and independently check link coverage, CSR adjacency, components, long
paths, dispatch interleaving and exact checkpoint branches. Step 3 records the
substantial cost of preserving ordered cleanup on dense noise; warm throughput
timings do not predict Qt's two-batches-per-paint latency.
Fitting tests compare ten Java captures, independently measure curve errors and
conservative bounds, and cover non-square/S/corner/degenerate paths, directed and
closed merges, deterministic refits, line reuse, failure/cancel checkpoints, and
actual GPU guide positions. The generation smoke also exercises every fitting
view and preference edits that preserve detector and straight-line resources.
Styled tests add independent distance/taper/alpha oracles, non-square strokes,
downstream Rotate/Polar/masks, deterministic colored overlaps, >1024-candidate
coverage, GPU style-version pins and budget failure. They check the original
quadratic PNGs and explain every coverage difference through the demonstrated
legacy /1000 lookup defect. `smoke_styled_canny` exercises the actual style tabs,
per-chain controls, exports, unchanged geometry/index/programs and guide exclusion.
`smoke_editor` exercises pixel/chain gestures, vertices, local/outer history,
zoom/pan/resize, Apply/Cancel and isolation from accepted exports.
`smoke_drawing_files` exercises Save/Load through the actual node controls, fresh-window
reopening, authored constraints, output equality, outer Undo/Redo, duplication,
independent styles/Use/reset/removal and failed-load retention.

Milestone 7 passed all 119 tests and eight Qt smoke suites on Windows 11 / RTX 4090
(NVIDIA 621.47) and Ubuntu 24.04.3 under WSLg on the same GPU (Mesa 25.2.8 D3D12,
OpenGL 4.6). See the [recorded platform results](docs/canny/step-7-validation.json).
The WSLg run selected hardware with process-local `GALLIUM_DRIVER=d3d12`,
`MESA_D3D12_DEFAULT_ADAPTER_NAME=NVIDIA`, `LIBGL_ALWAYS_SOFTWARE=0`, and
`QT_QPA_PLATFORM=wayland`; its default llvmpipe renderer does not satisfy validation.
Wait for WSLg's display sockets after distro startup. Native Linux driver/desktop
and Intel UHD 620 validation remain outstanding. The long 34k-pixel stress case
has a measured 37-second WSLg completion and a 90-second test deadline.

## Saving Canny drawings

Select a Canny Edge node and use **Save Canny Drawing…** or **Load Canny Drawing…**
in its controls or the Canny menu. Files use `.tsecanny`. Apply or cancel an editor
before saving; a generation draft stays private until Apply. Loading replaces the
selected node's drawing/settings as one outer Undo change and preserves its Use state
and node identity. Duplicate shares immutable drawing records until edited, with
independent controls and a new node identity. Reset clears styles; Discard drawing
removes the asset. Neither action is a detector regeneration.

Files retain working dimensions, coordinate metric, original generation provenance,
algorithm version, detector/fit/style settings, authored pixels, vertex constraints,
chain overrides and exact structural/geometry/identity records. Reopening restores
the retained drawing without detection or refitting. Spatial indices are rebuilt
on GPU. Detector intermediate caches, source images, GL handles, programs and undo
history are excluded. Reopen the source image separately; a changed input requires
Generate Edges or Keep current drawing before PNG export. Keep acknowledges the
new input while retaining the original generation provenance. Only retained graph/
fit views are offered after reopening; Generate recreates detector diagnostics.

Explicit Save/Load transfers opaque authored payloads for file I/O. Preview and
interactive edits retain their GPU-only path. Saving uses a temporary file and
atomic replacement. Loading validates version, metric, member sizes, checksums and
record directories before allocation, then publishes the complete version. Errors
leave the current drawing intact. GPU allocations and index scratch share the
256 MiB budget; authored component banks also need room in the 16 MiB editor arena
alongside pinned drawings/history. Save/Load are synchronous and may pause the UI
for large files. See the [file format, platform validation and measurements](docs/canny/step-7.md).

## Current scope

The legacy coordinate/mask transforms have GPU equivalents; Output's functionality
lives in the output panel. Complete Canny
raster detection is implemented, including optional histogram/remap,
Gaussian derivatives, interpolated suppression, and hysteresis to convergence.
It has cached GPU resources, bounded dispatch, cancellation, diagnostics, and
OpenGL 4.3 capability checks. GPU pixel graph cleanup, nodes, loops and compact
ordered chains are implemented in Canny Edge, with generation and graph review
inside the transform's workflow. Cleaned-pixel sampling composes with downstream
transforms per output subsample and participates in normal preview/export. Exact
checkpoint restore pins completed GPU versions. The 256 MiB payload budget
includes accepted/pending/retired/pinned resources; 2048² graph generation exceeds it.
GPU fits and a width-independent spatial hierarchy support styled line/quadratic
sampling at every final output subsample. Global/per-chain color/classes, legacy
taper, thick-chain shadows, White Fade and pixel/background layers are implemented.
Pixel/chain/vertex editing is implemented; free Bézier-handle dragging, Woodcut
and complete projects with embedded images are later work. The preview prefers a 4.3 context where available;
existing transforms remain usable on 3.3 devices. Canny has no CPU fallback.
There are no placeholder controls or CPU transformation paths.

Supersampling supports 1–8 per axis. Export is bounded by the device texture/
renderbuffer size and 32 million output pixels. There is no tiled export yet.
Export is synchronous and can pause the UI for large renders/PNG encoding;
background export jobs, export progress/cancel and asynchronous readback are later work.
Source images must fit a single GPU texture. Known software renderer names are
rejected by the UI; the active GL renderer is shown in the status bar. A GPU
context failure is reported there. Driver selection and integrated/discrete GPU
choice remain controlled by the operating system.
