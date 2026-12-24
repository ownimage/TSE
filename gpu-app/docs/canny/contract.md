# CannyEdge control and editor contract

This inventories the executable Java behavior for migration. See
[captured transform/generation defaults](controls.md) for all values, ranges, and
numeric steps obtained from live controls. Saved projects override these defaults.
Legacy spellings/property keys are recorded for reference, not required UI text.

## Main transform

- Width/Height start at 1000 and are disabled. Setting the previous transform
  copies its dimensions; they are the edge-map working dimensions, not a request
  to make export or preview the same size.
- Generate Edges opens generation settings; its OK renders the upstream prefix,
  runs the detector and twelve approximation stages, then equalizes length classes.
  Cancel restores the previous map. Opening generation temporarily clears the
  transform's current map and disables generation/edit actions.
- Edit Pixels requires an existing map. The editor returns a map; accepting
  changes creates one outer undo action. Cancel returns its opening map.
- Line Tolerance: 1.2 pixels by default, converted to metric tolerance by dividing
  by working height. Release/commit triggers reapproximation and refinement.
- Curve Preference: 1.2 by default, range .1–100; alters error-based curve
  refinement, not the detector. Commit triggers rerefinement.
- Show Pixels/Pixel Colour display authored edge pixels. Show Lines toggles fitted
  geometry; chain color, when present, overrides global Line Color. Line Opacity
  participates in the legacy accumulation/fade rules (review D3).
- Short/Medium/Long Line Length are thresholds on chain pixel counts. Counts below
  Short are hidden, then Thin, Normal, and Thick using strict `<` tests. Default
  thresholds 0/0/50 mean counts below 50 are Normal. They are not geometric lengths.
- Equalize sorts chains by pixel count and chooses thresholds using cumulative
  total pixel count, not equal numbers of chains. Presets: Custom, 25/25/25/25,
  20/30/25/25, 10/30/30/30 (hidden/thin/medium/thick fractions).
- Thickness defaults .5/1/1.5 working pixels are used as distance radii after
  height normalization. Do not assume these values are a conventional full stroke
  diameter. Candidate-search scaling has separate legacy inconsistencies (D8).
- Line End Shape: Square means constant radius; Straight linearly increases end
  radius; Curved uses a quadratic radius ramp. These names describe end taper,
  not three standard path cap primitives. End radius defaults to .5 of body radius.
- Line End Length Type chooses Percent (default 10%) or Pixels (default 50, selected
  initially). Taper uses the nearer end of the chain and stored segment positions/
  lengths. Legacy quadratic length is the sum of control-polygon edge lengths.
- Shadow draws thick-class lines only, with X/Y offsets in `/1000` image-coordinate
  units, thickness multiplier 1–10, color/opacity, and the original query order.
- White Fade follows the pixel/line/shadow evaluation and uses existing color
  accumulation. Exact partial-alpha behavior is demonstrated in D3.
- Use Transform guards the node in the render service; it is not a destructive
  edit to its pixel map. A source-to-output list is sampled in reverse order.

## Generation controls

Radius 5.61 (.1001–10), kernel width 13 (2–15), low/high thresholds 1 (0–100),
and Contrast Normalized false are UI defaults. The detector constructor alone
has different defaults (radius 2, width 16, thresholds 2.5/7.5). Fixtures set UI
values explicitly. UI thresholds divide by 100; the detector multiplies by 100
and rounds, so UI 1 becomes integer magnitude threshold 1.

Preview Size defaults to 800 (100–1000). Preview Position X/Y start at zero and
are disabled numeric fields; dragging changes the source-region position. The
preview detects a cropped region independently, so global connectivity and
histogram normalization can differ from full-map generation. Only accepted
full-map generation creates the authored drawing.

## Editor presentation and actions

Editor defaults come from `EditPixelMapDialog` and `Properties`: preview 800
(100–1000, step 50), zoom 2 (1–20, step 2; actual map/display operations use integer
zoom), origin 0/0, Show Graffiti true, Show Curves false, Auto Update Curves false,
Show Edges true, edge opacity 1, green edges, red nodes, light-gray working pixels.
The saved NY2 screenshot overrides Show Curves to true and zoom to 20.
The action defaults to On; brush Size defaults 1 (1–50, step 5).

| Action | Click / drag behavior | Options and restrictions |
| --- | --- | --- |
| On | Adds one edge pixel; drag fills missed positions and commits collected pixels at release | No adjustable radius. Shift-click draws from previous click. |
| Off | Removes edge pixels within a circular radius; drag applies along the stroke | Adjustable Size. Radius uses strict distance `< size / height`. |
| Toggle | Toggles each visited pixel | No adjustable radius; avoids immediately repeating the last pixel, but legacy does not deduplicate all revisits in a gesture. |
| Delete Pixel Chain | Collects touched edge pixels, deletes their complete chains | Adjustable Size; drag applies deletion at release. |
| Thickness | Applies to chains touched by collected pixels | Thick/Medium/Thin/None, Reset from length thresholds, or Map each old class to another. Adjustable Size. |
| Change Vertex | Adds an approximation vertex at a chain pixel; Shift removes it | Requires unambiguous single-chain membership. No control-point dragging. Does not change authored pixel positions. |
| Change Color | Applies chain color override to touched chains | Reset Color clears the override; otherwise use Chain Color. Adjustable Size. |
| Copy To Clipboard | Copies a selected chain as Java diagnostic fixture text | Diagnostic action, no drawing change. |
| Approximate Curves Only | Actually rerefines the whole map | Label/scope mismatch D7. |
| Delete all but this PixelChain | Keeps chains at the chosen pixel | No adjustable radius. |

All tools share the node-local map and height-normalized metric. Pixel brushes
use event-to-map conversion, while guides convert metric coordinates back into
the zoomed view. Preserve the Y-up to top-left conversion consistently for image,
hit testing, guides, and drags in the replacement.

Show Curves chooses the rendered Canny result versus upstream background;
Show Graffiti controls the chain/vertex/control-polygon guides; Show Edges controls
the colored edge/node rectangles. Auto Update Curves updates the rendered preview
after edits; with it off, guides can change while the rendered view is dirty until
Update Curves. It does not mean the edit is uncommitted to the editor's map.

Scroll changes zoom. Shift at drag start activates view pan; release ends pan.
That overlaps Shift-click's line/vertex meaning, so retain click-versus-drag
distinction. The old event handlers do not implement Escape gesture cancellation;
the new application's Escape behavior is an explicit improvement, not legacy parity.

The editor uses a 100-entry local undo buffer. A drag opens/closes a savepoint;
multiple pixel changes form one gesture. Undo/Redo updates curves/guides. Cancel
restores the opening map and OK returns the edited map to the transform's outer
history. Global threshold changes can reset default chain classes; reapproximation
can remove manually inserted vertices. Persistence of authored constraints through
refit therefore needs a deliberate replacement policy.

## Reference and scope boundaries

Sources: `CannyEdgeTransform.java`, `GenerateEdgesDialog.java`,
`epmd/EditPixelMapDialog.java`, `PixelMapActionService.java`,
`PixelMapApproximationService.java`, `PixelChainService.java`,
`PixelMapTransformService.java`, immutable `PixelChain`/`CurveSegment`,
`TransformResult.java`, and `KColor.java` in the main Java modules.

The new renderer must own raster stages, graph processing, fitting, picking and
styled samples on GPU. CPU calls made by this exporter are evidence collection
only. Cubic curves, free Bézier-handle editing, legacy-project import, and the
Woodcut transform are not implied by this milestone.
