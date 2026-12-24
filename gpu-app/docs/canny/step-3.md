# Step 3 — GPU pixel graph, ordered chains, and visible generation

Step 3 of `canny-edge-plan.md` is implemented. **Open an image, add Canny Edge
from the transform picker, and click Generate Edges… in that node's controls.**
Apply commits cleaned-pixel output to normal preview and PNG export. The Canny
graph tab reviews raw edges, construction/thinning/cleanup
stages, nodes and loops, component colors, and ordered-chain colors. It includes
detector controls, working dimensions, view bounds, progress, Cancel draft,
Apply, and Cancel and restore. Canny → Generate Edges / Ctrl+E operates on the
selected Canny node.

Generation samples **only the stack before that Canny node** as its upstream
input. View bounds crop the full working map for inspection; histogram,
neighborhoods and connectivity still include the full grid. Applied generated
pixels are evaluated inside inverse sampling at each output subsample, alongside
the normal Before/After and full-stack PNG paths. Graph review is node-local.
The current Canny transform implements pixel output; fitted styled curves and
editing remain subsequent milestones.

![Canny transform and applied pixel output](ui/gpu-generate-edges-main.png)

[Generate Edges dialog screenshot](ui/gpu-generate-edges-dialog.png)

The preview, source texture, framebuffer and context are shared with the main
app. No second source upload, GL widget, image readback, or Java runtime is needed.
The first generation can display an explicitly labelled draft raster while the
graph computes. Only Apply changes the transform's committed drawing; complete
drafts remain private to graph review. Cancel restores the exact opening graph
version and generation controls. Upstream/source changes retain the drawing and
mark its provenance stale; Generate Edges or Keep current drawing resolves it.

## Canny transform integration

Generation belongs to the **Canny Edge** transform and its selected-node
controls. Each immutable node has a stable drawing ID and independent generation
settings. Its context-owned committed graph is separate from the generation draft.
Precise requested settings survive Apply even when rounded thresholds reuse an
existing GPU result; controls and immutable resource provenance remain separate.
Repeated Canny nodes do not share drawings or detector controls. Moving a node
preserves its identity; removing/discarding it releases its assets and work.
Reset changes pixel style defaults and preserves drawing/generation settings/Use.

The implemented controls are Show pixels, pixel RGBA, background RGBA, Generate
Edges, Review pixels and chains, explicit Keep current drawing on stale input,
and Discard drawing. No curves, brush tools or unavailable style controls are
advertised as functional. An empty node contributes nothing until a drawing is
applied. With an applied drawing, its cleaned edge texture is sampled directly
in the composed fragment evaluator at each final subpixel; no source-sized styled
image is rasterized for downstream transforms. The native lookup uses Java Y-up
integer point coordinates, horizontal repeat, bounded Y and its closed top
boundary. Pixel and background contributions each enter the premultiplied
accumulator once. A transparent background preserves upstream content. This
explicit pixel behavior does not port the legacy accumulation defect or claim
the remaining White Fade/line/shadow evaluator is complete.

Normal preview/export binds committed versions. Draft generation never changes
them before Apply. Cancel preserves exactly the same committed GPU objects and
restores the opening private graph cache. Pixel color/background/Show pixels and
Use update uniforms without graph work; output dimensions, view size and downstream
edits do not redetect. A graph with changed upstream/source provenance stays
visible, but export requires Generate Edges or the explicit Keep current drawing
choice. Keep acknowledges the current input while retaining original provenance
and all payload/identity data. Source replacement keeps committed drawing pins.

Later Canny generation can evaluate earlier Canny output in its upstream prefix.
Cache signatures include those applied revisions and style values. A generation
job pins the exact upstream Canny versions at request time and uses those bindings
for every input tile, even if another drawing is committed meanwhile. This avoids
mixed-version working images and releases the pins with the existing job/fence
lifecycle. Shader/texture ownership stays in the one current GL context. The
fragment texture-unit limit is checked explicitly; there is one tiny four-byte
empty integer texture for ungenerated nodes, not another source-image upload.

Six integration tests independently verify native orientation, supersampling,
downstream composition, alpha/mask ordering, two Canny nodes, single-uniform style/
Use changes, stale-input choices/source retention, frozen upstream generation
bindings, independent node IDs, and sampler capacity failure. The main Qt smoke
test exercises picker-to-node generation/Apply, private drafts, all graph stages,
two independent drawings/settings, move/reset/bypass/discard/removal, stale input,
and exact Escape cancellation. The full suite now has **85 tests** and five Qt
smoke suites. The underlying graph algorithms and original Java captures remain
unchanged by this integration.

## Audited cleanup and ordering

`tse_gpu/pixel_graph.py` and `shaders/canny_graph_*.glsl` extend the GPU raster
pipeline. Python submits bounded dispatches and reads only small counters/status
records. It never traverses pixels, chain paths, or graph adjacency.

The detector's `writeEdges()` has a significant extra behavior: it calls `setEdge`
in X-major/Y-minor order, thinning neighboring pixels during construction. Porting
only `process02_thin` would change the drawing. GPU generation therefore keeps
the raw detector mask and performs this construction separately, then resets
metadata and follows the explicit legacy stages:

1. Ordered thinning with the four audited elimination predicates.
2. Node classification using the number of edge transitions around the eight
   neighbors, rather than assuming degree alone identifies legacy nodes.
3. Removal of non-node bridges touching at least two nodes, recursive thinning
   around removed bridges, then affected-node recalculation.
4. Collection and removal of bristles, with recursive thinning and node updates.
5. Removal of lone nodes.

Cleanup uses **one GPU invocation with an explicit continuation stack**. Each
dispatch executes at most 4096 events. Frames resume the depth-first sequence of
neighbor thinning, node recalculation, and final self-thinning. Stack capacity is
bounded by the compacted original pixel count and checked before writes. This
preserves mutation order without recursion in GLSL or CPU worklist processing.
Read-only stage snapshots separate parallel classification/marking reads from
writes; simultaneous deletion is not substituted for recursive thinning.

Bristle selection is order-sensitive. The GPU sorts node visits by the Java 11
captured map's bucket priority, using the `ImmutableIXY` coordinate hash and a
power-of-two bucket count at the default load factor. Ties use X-major pixel keys.
The sort is a deterministic GPU bitonic sort. This reproduces all captured cleanup
cases. The tie rule is explicit: it does not attempt to emulate every Java
HashMap collision-tree/insertion-history detail on arbitrary inputs. Future
compatibility failures must be captured individually, not hidden by image-error
percentages or a second backend.

All eight synthetic maps and both detector raw-map captures match **every
captured cleanup edge/node snapshot exactly**, then match ordered chains modulo
open reversal/closed cyclic origin. In particular, the junction keeps the legacy
center removal and four long arms; the bristle is removed; the rectangular loop
is thinned before tracing. The tests inject the captured raw detector mask to
isolate topology compatibility from the intentional full-hysteresis change in
step 2 and the established upstream alpha contract.

## Compaction, components, chains, and invariants

Hierarchical GPU exclusive scans produce deterministic pixel/node/seed/chain
offsets. A 256-thread shared scan emits block totals; totals are scanned recursively
and added back to child blocks. Only the final two count integers return to Python
for exact allocation. Capacities and storage-block limits are checked before
fill passes. No append buffer can silently truncate the graph.

The retained graph contains all bounded eight-neighbor pixel adjacency. Nodes
with residual ambiguous degree are explicitly split into structural nodes, and
reported separately; a chain traversal never arbitrarily drops a branch. Atomic
monotone root hooking/compression labels connected components to convergence.
Component IDs are minimum X-major pixel keys. A pure degree-two component gets
one synthetic node at its minimum pixel, giving a canonical loop start.

Each node-to-interior direction creates a trace task. Tasks walk at most **128
pixels per dispatch**, keeping their continuation state on GPU. Both orientations
are counted; only the canonical orientation survives: smaller endpoint first, or
smaller first neighbor for a loop. A second count/scan/fill pass writes compact
chain ranges and ordered pixel indices. It validates the counted length before
publishing. Closed loops repeat their start once at the end.

Java intentionally does not emit two-pixel chains between adjacent nodes. These
**direct node contacts** remain in the pixel neighbor masks and component labels,
and are counted separately; they are excluded from chain eligibility. This is why
the junction's four diagonal contacts do not become four extra short chains.
Tests require every remaining eligible undirected link to occur exactly once in
the chain stream, with no duplicate links or omitted non-node branches.

Node-to-chain CSR adjacency is emitted in fixed neighbor-direction order, with
chain ID and endpoint side per incidence. A loop has two incidences at its one
node. IDs/ranges and adjacency are deterministic across dispatch interleaving.
Component keys and chain endpoint/direction keys identify unchanged components
and chains independently of their dense buffer positions. Raw detector and
cleaned/authored-map revisions remain distinct.
The node review colors legacy nodes red, synthetic loop starts cyan, and additional
structural branch nodes amber; the dialog includes this legend.

### Retained GPU record layout

All indices in chain pixel streams are native `x + y * width` indices. Stable
pixel/component keys use `x * height + y`. Textures use native Java Y-up rows;
the shared diagnostic renderer converts top-left view bounds at its boundary.

| Buffer | Record |
| --- | --- |
| `pixels` | Four uints: native pixel index, eight-neighbor bit mask, compact node ID or `0xffffffff`, component key |
| `nodes` | Four uints: native pixel index, component key, adjacency offset, adjacency count |
| `chains` | Eight uints: pixel offset, pixel count, start node ID, end node ID, component key, closed flag, stable start pixel key, start direction |
| `chain_pixels` | Ordered native pixel indices |
| `node_chains` | Two uints per incidence: compact chain ID, endpoint side (0/1) |

Neighbor bit order is the actual Java stream: `(-1,-1), (0,-1), (1,-1), (1,0),
(1,1), (0,1), (-1,1), (-1,0)`. Graph flag bits are edge=1, node=2,
synthetic loop node=4, additional structural node=8. The graph flag texture and
component/rank/chain-ID textures support direct GPU review and later picking.

## Exact checkpoints and resource ownership

The Java `ImmutableNode` family is pseudo-immutable: one synchronized mutable
master moves between version nodes by undo/redo deltas. `ImmutableMap2D`,
`ImmutableMap`, the node table, chain collections, and index state all participate.
Those types are behavior references; uploading their object graph is not the
GPU implementation.

`GraphResult` is a completed immutable GPU version. `PixelGraphs.checkpoint()`
pins its textures/buffers by reference, with revision, generation settings,
component/chain identities and adjacency intact. Drafts allocate their own
mutable graph resources and reuse only immutable detector inputs. Restoring a
checkpoint changes the accepted version with **zero graph dispatches and zero
payload copies**. Tests alternate forward/backward across branches and compare
all texture/buffer bytes, identities and revisions exactly. A checkpoint remains
valid across source replacement, with its original provenance. Context shutdown
invalidates and releases all pins.

This is the generation-dialog checkpoint mechanism, not the complete brush undo
system from step 6. Future pixel/chain edits must retain the same exactness using
bounded GPU deltas/checkpoints and copy-on-write ownership of affected data.
Rerunning cleanup/fitting is not an undo implementation.

The renderer owns `PixelGraphs` in its existing context and shares the neighborhood
memory accountant. Accepted, pending, retired and pinned resources all count
toward the normal **256 MiB** payload budget. Cancellation/failure retires submitted
work behind fences, preserves the accepted version, and cannot publish partial
topology. Round/work guards report failure; no partial result is called success.
The default graph guard is 16384 dispatches. Existing raster resource/cache tests
continue to pass; threshold edits reuse blur, gradient and suppressed magnitude.

Every graph dispatch restores its own SSBO, sampler, image and uniform bindings.
This is necessary because preview rendering and other jobs use the same context
between dispatches. Qt submits at most two **total** raster/graph batches per
paint and restores its actual framebuffer/viewport. No `finish()` or full-map
readback occurs. Compact count/status reads are fence-polled with timeout zero.
Graph support checks 256-thread workgroups and seven compute SSBO bindings/blocks,
in addition to the step 2 checks. There is no CPU graph fallback.

## Memory and performance

For a grid of `N` pixels, retained raster and graph diagnostic textures cost
`80N + 2048` bytes, plus compact records `16A + 16V + 32C + 4P + 8S`, where A is
cleaned active pixels, V nodes, C chains, P ordered pixel entries and S endpoint
incidences. Tiny empty buffers have a 16-byte minimum. Working storage adds
approximately `32N`, original worklist/stack `12D`, bitonic order storage `8T`
(D detector pixels; T its next power of two), seed tasks `32S`, direction
references `64V`, scan-level totals/prefixes, and small control records.

The diagnostic snapshots intentionally retain each reviewable cleanup stage.
One 1024² result has an 80 MiB texture floor; initial graph work has an approximately
112 MiB floor before compact/sort/trace records. Old versions and replacement
drafts add to the peak. **2048² graph generation cannot fit the default 256 MiB
budget even without a previous graph.** The dialog defaults to 512²; larger
requests fail visibly and preserve the accepted result. These measurements do
not establish final supported drawing sizes after fitting/index/history buffers.

The [machine-readable benchmark](step-3-benchmark.json) records Windows RTX 4090
results for clean and noisy inputs, initial generation, threshold replacement,
and exact checkpoint restoration. Sources are 1024², sampled onto each working
grid. Normalization is on; clean radius is 5.61, noise radius 1.8, kernel 13;
threshold edits change 1/1 to 15/30. The measurement explicitly raises the payload
budget to 3072 MiB and the work guard to 65536 for large cases. It reports counts,
peak/resident bytes and small status transfers, with one upload per source and
zero image readbacks.

| Pattern / working grid | Initial total | Threshold edit | Initial peak | Replacement peak |
| --- | --- | --- | --- | --- |
| Clean / 1024² | 187 ms | 180 ms | 112.40 MiB | 160.48 MiB |
| Clean / 2048² | 353 ms | 345 ms | 449.17 MiB | 641.33 MiB |
| Clean / 4096² | 777 ms | 760 ms | 1795.83 MiB | 2564.16 MiB |
| Noise / 1024² | 6.42 s | 6.35 s | 127.92 MiB | 181.18 MiB |
| Noise / 2048² | 24.03 s | 24.17 s | 507.93 MiB | 719.47 MiB |
| Noise / 4096² | 81.05 s | 81.12 s | 1960.50 MiB | 2790.30 MiB |

For example, noise / 1024² retains 204737 cleaned pixels, 30135 nodes and 18893
chains; noise / 4096² retains 2569626 pixels and 175960 chains. Checkpoint restore
takes 0.028–0.047 ms of host bookkeeping in this capture, with no GPU dispatch or
copy. The 2048² noise case needs 17842 graph dispatches, exceeding the normal
16384 guard even with a raised memory budget; the measurement guard is explicit.

Timing intervals include allocation, CPU dispatch-feed and convergence-poll gaps
after warmup. They are throughput measurements, not Qt's two-batches-per-paint
latency or GPU busy-time claims. Ordered construction/cleanup is deliberately
serial on GPU to preserve the audited semantics. Dense noise is much slower than
sparse clean maps; optimizing that order requires its own fixture proof. Smaller
Intel UHD 620 and Linux validation remain outstanding.

## Verification and visible delivery policy

Six new real-GL tests cover all ten captured cases; independent graph/link/CSR
and component invariants; T/X and dense contacts; diagonal/seam/border cases;
isolated/short/disconnected and close parallel lines; a winding chain over 30000
pixels across partial tiles and hierarchical scans; interleaved jobs plus preview
binding changes; exact checkpoint branches/source replacement; cancellation,
memory/work guards and release. Test-only full-stage reads/CPU graph oracles are
never imported by the application.

`smoke_generate_edges` clicks the actual main-window action, changes generation
controls, reviews every stage, exercises Before/After/Edges and view bounds without
regeneration, verifies threshold reuse, keeps/reopens/regenerates/restores a pinned
version, checks stale upstream state, confirms normal export is independent of the
review tab, cancels with Escape, checks GL errors while current, and closes with
pending work. Its explicit UI screenshots are test-only.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m tests.smoke_ui
.\.venv\Scripts\python.exe -m tests.smoke_overlays
.\.venv\Scripts\python.exe -m tests.smoke_neighborhood
.\.venv\Scripts\python.exe -m tests.smoke_canny
.\.venv\Scripts\python.exe -m tests.smoke_generate_edges
.\.venv\Scripts\python.exe tools/benchmark_graph.py
```

The delivery plan now brings each useful review surface into the Canny transform as its
algorithm is completed: fitted-line/curve inspection in step 4, styled geometry
sampling in step 5, editing tools in step 6, and persistence/
remaining integration in step 7. New visible features should not wait for step 7.

Windows RTX 4090 validation passed **85 unit/GPU tests and all five Qt smoke
suites**. Java application sources, captured fixtures and dependencies are unchanged.
