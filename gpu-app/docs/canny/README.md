# CannyEdge milestone 0 — review package

This package records the completed milestone 0 behavior capture; the Java
application sources remain unchanged. Subsequent implementation results are in
[step 1](step-1.md), [step 2](step-2.md), [step 3](step-3.md),
[step 4](step-4.md), [step 5](step-5.md), and [step 6 editor/history](step-6.md). The decisions below identify the
compatibility questions for each implementation milestone.

Start with the [control/editor contract](contract.md), the [captured defaults](controls.md),
and the [fixture format and reproduction commands](../../tests/fixtures/canny/README.md).
The captures use Temurin Java 11.0.33.1 on Windows. Source and compiled-class
digests are in the fixture provenance file. The exporter is test-only; it is not
imported by `tse_gpu` and is not a CPU fallback for the replacement.

![Representative Java baselines](baselines.png)

The contact sheet shows isolated Canny drawings on a white background, not complete
saved stacks. Saved geometry is rendered without regenerating it. Geometry PNGs
use centered 2-by-2 samples per final pixel, evaluated by the original Java
`PixelMapTransformService` and accumulation code. The screenshot below captures
the actual full-stack NY2 application view.

![Original application with NY2](ui/saved-ny2.png)

## Captured examples

| Case | Size | Edge pixels | Chains | Segments / quadratic |
| --- | --- | --- | --- | --- |
| Synthetic detector, UI defaults | 160 × 128 | 757 after cleanup | 40 | 55 / 48 |
| Same source, contrast normalization | 160 × 128 | 621 after cleanup | 21 | 36 / 33 |
| Saved NY2, root copy | 1074 × 1520 | 88,768 | 3,742 | 6,071 / 5,099 |
| Saved NY2, Java test-resource copy | 1074 × 1520 | 88,768 | 3,742 | 6,071 / 5,099 |
| Saved Newcastle | 1300 × 940 | 158,841 | 13,384 | 18,377 / 13,683 |

The two NY2 files contain the same drawing geometry but different saved editor
settings. Both are captured independently and have independent source digests.
Eight additional pixel maps cover a straight chain, a junction, a closed loop,
diagonal pixels, image borders, a bristle, a partly disconnected arc, and an empty
map. An independently constructed quadratic isolates curve rendering from fitting.
Focused probes cover hysteresis, border lookups, accumulated alpha, and colored
overlap. There are 16 cases in total.

For both detector cases, the data includes original/normalized luminance,
X/Y convolutions, gradients, suppressed magnitudes, hysteresis output, the raw
binary mask, the detector's pixel map, and all twelve graph/approximation stages.
Every synthetic map also captures all twelve stages. Saved drawings capture their
existing maps, ordered chain pixels, nodes, vertices, segments, styles, and renders;
they are not claimed to be freshly regenerated detector results.

## Review decisions and demonstrated differences

| ID / classification | Evidence | Recommendation for the replacement |
| --- | --- | --- |
| D1 — demonstrated defect: incomplete hysteresis | The single strong center in `hysteresis-branch` is connected to 12 weak pixels. Independent eight-neighbor traversal reaches all 13; Java retains only 4. `follow()` returns after one neighbor. | Require full connectivity to convergence. Review the resulting drawing differences rather than matching this incomplete mask. |
| D2 — unresolved border policy | In `semantic-probes`, an X lookup at −1 wraps to pixel 31 when `is360=true`, while checking whether the same out-of-bounds neighbor is an edge returns false. Y lookup outside the map is absent. The detector has its own convolution border exclusion. | Make detector/graph/edit borders explicit. Recommend bounded detector/topology with existing horizontal-repeat final image sampling; decide whether cross-seam chains are a desired additional behavior. |
| D3 — demonstrated accumulation defect | An empty Canny pass changes accumulated premultiplied RGBA `(0.2, 0.1, 0, 0.5)` into `(0.25, 0.125, 0, 0.75)`. Applying half White Fade next produces alpha `0.96875`. The service reads accumulated color and submits it to `setColor()` again. | Define a Canny contribution separately and accumulate it once. Approve the White Fade/mask semantics with partial-alpha fixtures before changing the shader evaluator. The captured numbers describe the defect, not a required GPU result. |
| D4 — demonstrated nondeterministic overlap; policy unresolved | `quadratic` contains two coincident red/blue chains. Two independent captures selected different colors at the same sample: red, then blue. Java uses a HashSet and `findAny()` to choose a hit; it does not define a stable layer order or blend both chains. Both candidates and the observed selected color are retained. | Select a stable rule, preferably explicit chain order/priority with one hit contribution, before establishing colored-overlap goldens. Do not enforce the incidental Java winner across machines. |
| D5 — demonstrated invalid saved geometry/metadata | NY2 contains 32 nonfinite numeric geometry fields; Newcastle contains 248. They are exported as explicit `"NaN"`/`"Infinity"` strings, never hidden as zero/null. Node raster flags also outnumber actual node records: 7,006 vs 7,001 for NY2; 19,838 vs 19,801 for Newcastle. Actual node-to-chain references resolve. The saved drawings still render in Java. | Reject nonfinite new fits and inconsistent node metadata. Define repair/reporting for old assets as part of any future importer. These files are evidence, not valid input templates for new geometry. |
| D6 — compatibility with fit/order questions | Cleanup mutates neighborhoods in order. The junction loses its center pixel and becomes four chains; the bristle is removed; straight input can end as a collinear quadratic. Loop/start direction and fit length affect taper. | Preserve demonstrated drawing behavior initially. Review any parallel cleanup/fit differences at the graph milestone; do not replace it with an unrelated skeletonizer or fitter by name alone. |
| D7 — demonstrated scope/wording mismatch | Approximate Curves Only calls whole-map `actionRerefine`, although launched by clicking one chain. Change Vertex adds/removes fitting vertices; it does not expose draggable Bézier control points. | Label refinement scope explicitly. Preserve vertex insertion/removal. Treat direct control-point editing as separate scope. |
| D8 — unresolved width/shadow semantics | Actual stroke width uses working-height normalization; the candidate search contains `/1000` scaling and swapped thin/medium variables. Shadows query thick chains only and reuse per-chain color overrides. | Keep captured style examples as comparisons; settle corrections with close-up fixtures before implementing a conventional stroke renderer. |

The optional histogram normalization is also captured as its executable remap,
not replaced by a standard equalization formula. The detector reads encoded RGB
and ignores input alpha, including RGB under alpha zero. This is established
compatibility behavior to discuss if transparent inputs should change.

Step 5 now records the GPU evaluator's explicit D3/D4/D8 decisions: contributions
enter once, overlap uses deterministic chain/segment priority, and candidate
queries use actual working-height radii. Its independent comparisons explain every
changed subpixel in the three analytic taper PNGs through the legacy undersized
lookup. The original observations and captured artifacts above remain unchanged.

## Running-application observations

The original application was launched with `NY2.jpg`, loaded its corresponding
saved transform file, and displayed the expected stylized output. Generate Edges
opened a region preview with radius 5.61, low/high 1, kernel width 13; cancelling
returned to the existing drawing. Edit Pixels opened at the saved zoom 20 with
colored edge pixels, fitting vertices, control polygons, and the actual styled
curve. Its action list was inspected. Cancelling returned to the main view.

![Generate Edges region preview](ui/generate.png)
![Pixel and curve editor](ui/editor.png)
![Editor actions](ui/actions.png)

Raw accessibility snapshots accompany the screenshots. Model edit behavior is
verified separately through the actual Java action services: vertex count changes
2→3→4→3, color/thickness edits preserve pixel locations, removing a middle pixel
splits one chain into two, and reinserting it joins the chain again. Delete/keep
actions are also captured on synthetic data. These are service-level checks, not
a claim that every legacy mouse gesture has an automated UI test.

Two runtime limits are recorded: the first no-argument launch hit an existing
default-project load error constructing the pixel editor without a pixel map;
opening NY2 explicitly succeeded. The generation preview emitted an Aparapi
device fallback warning. The portable detector oracle is therefore explicitly
the single-thread Java implementation with the UI's parameter defaults; it does
not claim cross-device OpenCL equivalence. Existing engine selection will not
be ported.

## Comparison rules for subsequent milestones

| Data | Proposed comparison rule |
| --- | --- |
| Decoded source, dimensions, luminance, UI scaling | Exact integers and explicit origin conversion. |
| Convolution/gradient float arrays | Start at absolute `1e-5 + 1e-5 × abs(reference)`; report maximum error and coordinates. Inspect near-threshold decisions separately. |
| Suppression, threshold masks, cleanup, graph topology | Exact on small fixtures after approved D1/D2/D6 differences. Never accept a percentage of missing connected edges as numerical tolerance. |
| Chains/loops | Compare canonical ordering while allowing reversal/cyclic start only where style and taper semantics remain equivalent. Check adjacency and pixel coverage as well as counts. |
| Fits | Compare positions in working-pixel units; start with 0.05 pixel for equivalent vertices/control geometry and explicitly check the intended Line Tolerance bound. Legacy refinement exceptions need individual review. |
| Curve distance | Independent double-precision/analytic fixtures; errors below 0.01 output pixel at the tested export size, including endpoints and degenerate curves. |
| Styled samples/PNG | Start at 2/255 per channel with matched centered sampling. Report coverage-edge differences separately with distance measurements; no blanket exception for whole images. |
| Edits/undo/cancel | Exact authored state and topology, unchanged unrelated components, no lost overrides without an explicit split/merge policy. |

These are initial review criteria, not measured GPU parity claims. The captured
defects remain identifiable in the oracle tests; later GPU tests must assert
the approved replacement behavior rather than treating every Java value as correct.

## Verification

The capture compiles and executes against the existing Java build. Eight automated
contract tests verify artifact digests/completeness, independent hysteresis
connectivity, border/alpha discrepancies, detector-array dimensions and PNG row
orientation, loop topology, edit effects, quadratic coefficients and taper variants,
and both saved drawings. The main implementation plan remains
[here](../canny-edge-plan.md).

A second independent capture reproduced the other case data, the quadratic's
geometry/metadata, and all 38 PNGs exactly. Only the sampled colored-overlap winner
changed. The [repeatability report](repeatability.json) records those differences;
the PNG set does not include a colored-overlap image, so its identical bytes do
not contradict the probe. The full automated suite passed **53 tests** on the
NVIDIA RTX 4090, including the eight new contract tests.
