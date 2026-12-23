# Through Strange Eyes — GPU first slice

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
2. Move the horizontal wrap control. It implements the original Rotate
   transform with Point disabled: source x = `(output x + offset) mod 1`.
   A value of 0.25 moves source content left by one quarter; 1 equals 0.
3. Set output dimensions and supersampling. For example, 4 per axis evaluates
   16 samples per final pixel and saves the requested dimensions.
4. Save PNG (Ctrl+Shift+S). Transparency is preserved; the preview checkerboard
   is excluded from output.

The preview preserves source aspect ratio. Width and height are independent
export controls, so changing their ratio stretches the exported unit square.
Preview uses one sample/pixel at viewport resolution; supersampled export may
look smoother. Sampling, wrap, interpolation, alpha averaging and preview
compositing all execute in the shader. Image decoding/encoding and EXIF orientation
handling execute on CPU. This version uses encoded RGB values, without ICC color
management or linear-light conversion; files are rendered as 8-bit RGBA.

Opening uploads the source once. Moving the control updates a float uniform and
redraws directly to Qt's framebuffer. Export creates an output-sized GPU target
and reads back only the finished RGBA image. No source upload occurs on export,
resize or control changes. See the root `AGENTS.md` for the plan for persistent
Canny buffers, stage-specific invalidation and the remaining transforms.

## Validation

From this directory:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m tests.smoke_ui
```

The renderer tests execute real GL shaders. The UI smoke test briefly opens a
window and writes generated input, PNG output and a UI capture to the ignored
`.test-output/` directory. Initial tests passed on an NVIDIA RTX 4090 / Windows.

## Current scope

Only horizontal wrap is implemented. Point rotation, adding/reordering transforms,
Canny, vector editing, legacy project loading and other transforms are later work.
There are no placeholder controls or CPU transformation paths.

Supersampling supports 1–8 per axis. Export is bounded by the device texture/
renderbuffer size and 32 million output pixels. There is no tiled export yet.
Export is synchronous and can pause the UI for large renders/PNG encoding;
background jobs, progress/cancel and asynchronous readback are later work.
Source images must fit a single GPU texture. Known software renderer names are
rejected by the UI; the active GL renderer is shown in the status bar. A GPU
context failure is reported there. Driver selection and integrated/discrete GPU
choice remain controlled by the operating system.
