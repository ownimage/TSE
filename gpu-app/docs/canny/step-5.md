# Step 5 — styled geometry inside inverse sampling

Step 5 of `canny-edge-plan.md` is implemented. **Add Canny Edge, Generate Edges,
then Apply.** Fitted lines and quadratic Béziers now participate in normal
Before/After preview and PNG export. No styled drawing is baked into a
working-grid texture: the fragment evaluator queries retained geometry at every
mapped final subsample, including after Rotate, Polar or other downstream nodes.
New nodes use Show lines on and Show pixels off, matching the Java display defaults.

![Styled Canny output and live controls](ui/gpu-styled-canny-main.png)

[1280 × 960 PNG export](ui/gpu-styled-canny-export.png)

The selected Canny node has six style tabs:

| Tab | Working controls |
| --- | --- |
| Lines | Show lines, RGBA, opacity, thin/medium/thick radius in working pixels |
| Lengths | Custom hidden/thin/medium count thresholds; 25/25/25/25, 20/30/25/25 and 10/30/30/30 distributions |
| Ends | Square/straight/curved taper; percent/pixel extent or Off; endpoint radius fraction |
| Shadow | Show, X/Y-up offsets in image units /1000, radius multiplier, RGBA and opacity |
| Pixels | Show pixels, pixel RGBA, White Fade, background RGBA |
| Chain | Retained chain ID, From length/Hidden/Thin/Medium/Thick override and optional RGBA override |

The Chain selector reads one 32-byte identity/metadata record when selection or
the accepted revision changes. It does not download chains or images. Its
overrides use stable component/start/direction keys, independent of dense chain
slots. Unmatched override keys stay in immutable state; source regeneration does
not silently delete them. Pixel brush/picking, split/merge style reconciliation,
vertex editing, local undo and drawing persistence remain steps 6–7. Reset selected
transform resets styles and keeps the drawing; Discard clears the drawing and
its chain overrides. Generation still belongs to the selected Canny node.

## GPU spatial hierarchy

`tse_gpu/geometry_index.py` and `shaders/canny_geometry_index.glsl` build a
width-independent binary bounding-box hierarchy after fitting. Segment count comes
from the existing GPU count/scan/fill. Compute prepares Morton center keys, performs
deterministic bitonic sorting, fills leaves and reduces parent bounds in bounded
tiles. Conservative control-polygon bounds retain every quadratic extremum.
Large or overlapping segments occur once each, rather than filling an unbounded
number of grid bins. There are no fixed candidate lists to truncate.

For S segments, L is the next power of two of max(S,1), and the heap contains
`2L−1` nodes. Each node has its bounds, a successor link and minimum chain/segment
priority. Stackless traversal descends intersected nodes and follows successor
links over rejected subtrees. Priority bounds can reject a subtree after an
earlier deterministic hit. Hidden chains remain subject to exact traversal: a
test and benchmark place the only visible chain after 1030 overlapping candidates.

Query expansion uses the current maximum thin/medium/thick radius, normalized
by the working height; shadow queries include their radius multiplier. Width,
taper, color, opacity, class thresholds and shadow edits do not rebuild bounds,
geometry, detectors or shaders. Style data never enters a geometry cache key.

The retained `geometry_data` SSBO contains:

- A 64-byte header with node/leaf/segment/chain counts and three distribution
  threshold rows.
- 32 bytes per hierarchy node: conservative bounds and traversal/priority metadata.
- 32 bytes per raw chain slot: pixel count, legacy total length, stable key and
  endpoint metadata. Merged-away slots have zero counts.

GPU length sorting and scans derive each preset's thresholds by cumulative total
pixel count, using Java's strict `currentLength > threshold` rule. Equal-length
chains share a threshold. The fragment evaluator assigns Hidden/Thin/Medium/Thick
using strict `<` comparisons, then applies an explicit chain override. Custom
0/0/50 thresholds remain the initial setting; presets can be selected explicitly.
No Python loop classifies chains or computes length distributions.

## Analytic sampling and style formulas

`canny_sample_math.glsl` finds the closest parameter and squared distance. It
includes endpoints and all stationary roots of the distance derivative. Double
arithmetic isolates roots in monotonic cubic intervals, with bounded bisection;
the final parameter/distance return as floats. Lines, exactly degenerate curves,
repeated endpoints, near-straight quadratics and far control points remain finite.
An independent golden-section oracle checks the tested distance error below
0.01 output pixel at an 8192-pixel scale, including multiple stationary points.

Retained geometry uses Java Y-up height units. Public top-left UV becomes
`(uv.x*workingWidth/workingHeight, 1−uv.y)` at this node. All radii divide by
working height; export size never changes thickness class or fitting. Source and
pixel lookup retain their established horizontal-repeat/bounded-Y behavior.
Geometry uses its own bounded spatial positions; no implicit repeated line asset
is introduced outside that domain.

The closest parameter determines segment position using retained legacy segment
length/start positions. Quadratic length remains the **control-polygon length**.
Taper uses distance to the nearer chain end. Square is constant radius, Straight
interpolates endpoint/body radii linearly, and Curved uses `2f−f²`. Percent extent
uses total chain length; Pixels uses working-height conversion. Zero total length
has a finite point/line evaluation. Off explicitly disables end taper.

Normal line color is global RGBA or the chain override; opacity multiplies its
alpha. Shadows query Thick chains only, independently of Show lines, with the
legacy offset direction and lower-bound clamp. A chain RGBA override also applies
to its shadow, as in Java. The nonsensical unit-versus-pixel upper-offset wrapping
is not introduced; geometry queries retain their actual bounds.

## Explicit compatibility decisions

The existing [milestone 0 discrepancies](README.md) identify the relevant defects:

- **D3, contribution accumulation:** pixel, one line hit, one shadow hit, White
  Fade and background each contribute once through the premultiplied accumulator,
  in that order. White Fade is white behind the existing contribution with its
  amount as alpha. It also works without an applied asset; background still needs
  an asset. Upstream content fills the remaining transparency. Already accumulated
  downstream colors are not fed through `setColor()` a second time. This preserves
  the explicit single-contribution behavior established by the pixel transform.
- **D4, overlap:** choose the lowest retained chain slot, then lowest segment ID,
  among actual hits. Contribute once even if multiple segments/chains overlap.
  The rule replaces HashSet/findAny nondeterminism; BVH traversal order does not
  choose the winner. Transparent chosen colors do not reveal a different chain.
- **D8, search width:** use actual working-height radius, with one shadow
  multiplier. Do not port the /1000 candidate-search scale, swapped thin/medium
  temporary values or doubled shadow query multiplier. The actual legacy stroke
  radii, taper formulas and thick-only shadow classification remain implemented.

The pinned analytic quadratic PNGs demonstrate D8 concretely. At 256² with 2×2
samples, corrected coverage changes **158 Square, 79 Straight and 92 Curved
pixels** by more than 2/255. Every changed pixel is checked independently:
the correct stroke covers one or more subsamples whose cells are absent from
Java's undersized candidate search. Reconstructing Java's center-cell index and
query bounds explains its captured value within 2/255; the analytic distance
oracle explains the GPU value within 2/255. There is no percentage-based image
exception or second legacy renderer. Original Java files/captures stay unchanged.

![Corrected full-radius analytic curve](ui/gpu-styled-quadratic-Square.png)

[Original Java comparison image](../../tests/fixtures/canny/quadratic-Square.png)

## Ownership and real execution path

Each Canny shader node binds three SSBOs: retained segments, hierarchy/metadata,
and sparse overrides. Limits are checked before compilation; three fragment SSBO
blocks per Canny and eight compute bindings/blocks are required. The main picker
uses the negotiated context's actual capacity. Existing coordinate/mask stacks
stay on GLSL 3.3; stacks containing Canny use GLSL 4.3. There is no CPU renderer or
silent Canny fallback on 3.3 hardware.

`canny_style.py` owns sparse 32-byte override records, sorted by stable key.
Unshared edits write changed records only. A generation job pins the exact graph,
hierarchy and override version used by its immutable upstream prefix. Editing a
pinned style creates a GPU copy of the small sparse buffer and writes changed
ranges; submitted old versions retire behind nonblocking fences. Scalar styles
remain uniforms. Prefix dependency keys include applied geometry revision and
the immutable override tuple, preventing mixed-version input tiles.

The existing checkpoint mechanism pins hierarchy and geometry bytes with the
drawing. Draft generation, fitting/index failures, Cancel and source replacement
preserve accepted assets. Style allocation failure preserves pinned records and
rejects the failed UI edit; capture failure releases any earlier pins. All work
uses the owning Qt GL context and its actual framebuffer; no routine `finish()`
or preview image readback is introduced. Preview/export share the same evaluator.

The shared 256 MiB payload budget includes accepted/pending/retired/pinned index
and sparse-style buffers. Additional index payload is
`64 + 32*(2L−1) + 32*C` bytes for C chain slots. Scratch includes Morton/length
orders and scan storage, then releases at publication. Sparse buffers use a
power-of-two capacity with a 32-byte minimum. Fixed empty bindings, programs,
driver allocations and final output framebuffers are separate from asset payload.
Existing 2048² graph-generation limits remain; the hierarchy does not remove them.

## Verification and measurements

The **102-test suite and all six Qt smoke suites pass** on Windows / RTX 4090.
Nine styled-sampling tests cover independent distance/taper/alpha oracles,
non-square thickness, masks, Rotate/Polar, repeated nodes, bypass, deterministic
colored overlaps, equalization and per-chain classes/colors, >1024 candidates,
frozen upstream versions, sparse 32-byte updates and budget failure. Existing
checkpoint, source-retention, fitting, GPU transfer and orientation tests pass.
The coordinate-only renderer suite still runs on an actual 3.3 context; Canny
composition tests explicitly require 4.3 rather than skipping failed GPU setup.

`tests.smoke_styled_canny` exercises the main window's style tabs, checkbox and
per-chain controls, normal/large PNG exports, Reset, unchanged segment/index/program
objects and guide exclusion. The other five smoke suites remain required.

The [benchmark capture](step-5-benchmark.json) uses real retained 512² generation,
one persistent source upload and warm completed draws. Reproduce with
`python tools/benchmark_styled_canny.py` from `gpu-app/`.

| Final draw | Samples per axis | Approximate GPU time on RTX 4090 |
| --- | ---: | ---: |
| 1024² default styles | 2 | 3 ms |
| 1024² wide strokes | 2 | 8 ms |
| 1024² thick-chain shadows | 2 | 7 ms |
| 1024² default styles | 4 | 12 ms |

The 1031-coincident-segment cases render at 512² in about 0.6 ms completed-draw
wall time when all are visible, and 1.2 ms when only the last chain is visible.
These small cases use wall time because the driver's GPU timer returned values
below useful resolution. The benchmark validates one RGBA pixel after timing
each scenario; it does not read a full image. Application image-readback counters
remain zero. Timings exclude PNG encoding and final-output readback. Smaller
Intel UHD 620 and Linux remain untested; no performance claim is made for them.

Implementation references: [ModernGL buffer ownership and copy/update API](https://moderngl.readthedocs.io/en/stable/reference/buffer.html)
and the [OpenGL GLSL specification](https://registry.khronos.org/OpenGL/specs/gl/GLSLangSpec.4.60.pdf).
