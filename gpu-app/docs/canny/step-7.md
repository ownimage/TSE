# Step 7 — standalone drawing files and integration

The node controls and Canny menu now provide Save Canny Drawing / Load Canny Drawing
(`.tsecanny`). Load replaces a drawing as one outer Undo entry, retaining the target
node's identity and Use state. Generation drafts and uncommitted editor gestures
remain private. The source image and complete transform document are not part of
a drawing asset; general project persistence and Java project import remain separate.

Duplicate is available for every implemented transform. A duplicated Canny node
gets a new drawing ID and shares immutable geometry; subsequent styles, drawing
edits, Use, moves, reset and removal are independent. Moving/duplicating can change
the upstream input and therefore stale provenance. Removal releases accepted
records even when that node never opened a generation dialog. Reset parameters
and Discard drawing remain separate actions.

## Format and lossless restoration

`tse_gpu/drawing_file.py` writes a version-1 ZIP with `drawing.json` and compressed
opaque little-endian binary members. The format and algorithm version are checked
explicitly; incompatible versions fail without changing the current drawing.
The manifest declares top-left image coordinates, bottom-left native records,
height-normalized geometry and centered pixels.

The asset retains working dimensions, detector/fit/global style settings,
per-chain overrides, authored map, graph flags/labels, authored vertex constraints,
ordered pixels, nodes/adjacency, chain identities, established fitting vertices,
straight/quadratic records and component style records. Shared component banks
and chunk aliases retain their relationships. Generation provenance contains the
decoded source's RGBA/dimension digest and effective upstream parameters/content
identities. Keep current drawing stores a separate input acknowledgement. Neither
reopening nor Keep changes the original generation provenance.

No GL handles, source texture, detector convolution/gradient intermediates,
continuations, programs, undo history or disposable spatial indices are serialized.
The loader restores structural records and uses the existing bounded GPU passes
to rebuild BVHs and top-level component/chain lookup tables. It never reruns
detection, graph cleanup, chain extraction or fitting. Component record references
are relocated by `canny_drawing_relocate.glsl` into new arena allocations; native
pixels and geometric payloads stay opaque to Python. Loading alongside an existing
drawing and into a fresh renderer are both covered.

Save reads payloads only for explicit file I/O and writes a sibling temporary file,
flushes it and atomically replaces the destination. Load checks ZIP membership,
duplicate references, bounded uncompressed sizes, SHA-256 checksums, settings,
coordinate/algorithm versions, record sizes and component directories before GPU
allocation. Limits are 256 MiB of file payload and 4 MiB of JSON metadata. These
checks detect corruption; checksums are not authentication. Publication happens
after complete restoration. Failed writes retain the old file; failed reads,
allocation or index restoration retain the accepted drawing.

After reopening, graph/chain/fit review works in the same preview/context. Detector
diagnostic choices are disabled because their caches were not saved. Refit current
chains opens the authored editor; Generate explicitly replaces from the input.
Preview/export remain inverse sampling with existing origin, alpha, style ordering,
downstream mapping and supersampling semantics. Editor guides do not enter export.

## Memory and timing

File operations are explicit and synchronous. Index reconstruction polls completion
fences with a 30-second failure guard; it is not an interactive preview readback.
All restored records and index scratch share the existing 256 MiB GPU budget.
Authored component banks additionally require contiguous space in the fixed 16 MiB
arena alongside pinned drawings/outer history. A failed allocation does not evict
accepted drawings or publish partial work. An initialized editor arena remains an
owned reusable resource; temporary records retire behind fences.

The [Windows benchmark](step-7-benchmark.json) uses edited two-line 512²/1024² maps
on RTX 4090, driver 621.47. Files were approximately 124/422 kB for 9.54/37.96 MB
of uncompressed authored payload. Save took 52/71 ms; read/validation 14/41 ms;
GPU restoration/index rebuild 55/27 ms. These are individual throughput captures,
not UI latency targets. Both reopened outputs were byte-identical, with zero
detector input runs, graph builds or line fits. 2048²/4096² generation remains
outside the existing shared budget; no CPU fallback or reduced-resolution asset
substitution is supplied.

## Validation

The five new GPU persistence tests cover all ten captured topology maps, fresh
renderer reopening, non-square edited geometry, vertex constraints, authored chain
styles, relocation beside existing allocations, continued editing, content identity,
stale/Keep provenance, corrupt/unsupported files, atomic save failure, memory failure
and cleanup after a partial GPU restore. Output comparisons use matched final
subsamples with a downstream rotation. The new Qt smoke exercises actual node
buttons/menu integration, fresh-window reopening, outer Undo/Redo, supported review
views, duplicate/settings/Use/reset/removal and failed-load retention.

Both platforms passed 119 unit/GPU/orientation tests and all eight real-Qt smoke
suites, including node-owned generation, styled output, the editor and file reopening:

| Platform | Runtime and driver | Unit suite |
| --- | --- | --- |
| Windows 11, RTX 4090 | Python 3.14.7, OpenGL 4.3, NVIDIA 621.47 | 119 passed, 93.7 s |
| Ubuntu 24.04.3 / WSLg, RTX 4090 | Python 3.12.3, Mesa 25.2.8 D3D12, OpenGL 4.6, Windows host driver 621.47 | 119 passed, 147.2 s |

The [platform record](step-7-validation.json) includes package versions, hardware
selection, commands/log locations and final strengthened persistence checks.
Linux testing exposed
corruption of component updates to the fitting shader's shared continuation struct
on Mesa D3D12. Continuations now mutate in lane-zero private state and publish
whole vectors at each event boundary. The previously stalled loop completes and
the captured geometry/output suites verify that this changes no fitting decisions.
Linux runs use an actual D3D12 NVIDIA adapter, not the default llvmpipe renderer.
The 34k-pixel winding-path stress case completed in 20.4 seconds on Windows and
37.0 seconds through WSLg, with 14,975 fitting dispatches on each. That case now
has a 90-second test deadline; its structural invariants and production work
guard are unchanged. Linux editor keyboard checks also exposed that Qt's native
Redo binding differs: Ctrl+Y is now explicitly supported alongside native redo.
Fresh-window reopening exposed ModernGL's cached context detection selecting GLX
on the second Wayland window. Each preview now wraps Qt's actual current context
through ModernGL's current-context loader, including subsequent EGL widgets.
Native Linux discrete/integrated drivers and Intel UHD 620 remain separate targets;
WSLg results must not be described as native NVIDIA Linux-driver validation.

From `gpu-app`, run the full unit suite and all eight smoke modules listed in the
README. `tools/benchmark_drawing_files.py` recreates the persistence capture.
Existing Java sources, dependencies and pinned Java fixtures are unchanged.
