# Through Strange Eyes — GPU application

A clean PySide6 application with GLSL rendering. The Java application remains in
the parent project; this app does not call its renderers.

## Run on Windows

Requires Python 3.14 (the version tested here), a hardware OpenGL 3.3 driver and a
desktop session. The local `.venv` is already set up in this workspace. Run from
the repository root:

```powershell
.\gpu-app\run.ps1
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
2. Choose **Horizontal wrap** or **Crop** in the transform picker and click **Add**.
   New transforms go at the end of the stack. You can add either type repeatedly.
   Select a row to edit its controls, use **Up / Down** to reorder it, or **Remove**
   to delete it. Each row keeps its own settings when moved or selected again.
   Removing every row shows the original image. **Reset selected transform**
   restores that row's defaults.
   Each parameter has a **Slider / Number** button to switch its editor. Values
   and limits are shared between both modes; sliders show a numeric readout.
3. Try the transforms:

   - **Horizontal wrap** implements the original Rotate with Point disabled:
     source x = `(output x + offset) mod 1`. A value of 0.25 moves source content
     left by one quarter; 1 equals 0. The app starts with one wrap at zero.
   - **Crop** fills the output with a rectangle in its input. Left/top/right/bottom
     range from 0 to 1, with (0, 0) at the top-left. Defaults select the central
     80%; use 0/0/1/1 for the whole input. Bounds cannot cross. Crop changes the
     sampled region; export dimensions remain independent.

   The list reads from source at the top to output at the bottom. Sampling walks
   backwards, matching the Java application: `[Wrap, Crop]` samples
   `Wrap(Crop(output_coordinate))`. Swapping these rows gives a different image.
4. Set output dimensions and supersampling. For example, 4 per axis evaluates
   16 samples per final pixel and saves the requested dimensions.
5. Save PNG (Ctrl+Shift+S). Transparency is preserved; the preview checkerboard
   is excluded from output.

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
Preview draws directly to Qt's framebuffer. Export creates an output-sized GPU
target and reads back only the finished RGBA image. No source upload occurs on export,
resize or control changes. See the root `AGENTS.md` for the plan for persistent
Canny buffers, stage-specific invalidation and the remaining transforms.

## Validation

From this directory:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m tests.smoke_ui
```

The renderer tests execute real GL shaders, including crop coordinates, inverse
stack order, repeated types, empty stacks, composition without intermediate
filtering, and resource/uniform counts. The UI smoke test exercises the picker,
add/move/remove/reset, selection and independent row values, bounds validation,
slider/number switching without changing state or GPU resources, empty stacks,
square preview in wide and tall windows, PNG export and resize. It briefly opens a window and writes
generated input, PNG output and a UI capture to the ignored `.test-output/`
directory. These tests passed on an NVIDIA RTX 4090 / Windows.

## Current scope

Horizontal wrap, Crop and ordered transform controls are implemented. Point
rotation, Canny, vector editing, project persistence and other transforms are
later work.
There are no placeholder controls or CPU transformation paths.

Supersampling supports 1–8 per axis. Export is bounded by the device texture/
renderbuffer size and 32 million output pixels. There is no tiled export yet.
Export is synchronous and can pause the UI for large renders/PNG encoding;
background jobs, progress/cancel and asynchronous readback are later work.
Source images must fit a single GPU texture. Known software renderer names are
rejected by the UI; the active GL renderer is shown in the status bar. A GPU
context failure is reported there. Driver selection and integrated/discrete GPU
choice remain controlled by the operating system.
