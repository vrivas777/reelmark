# Reelmark

A desktop review and annotation player for VFX and CGI dailies. Load plates, image
sequences and movies, view them through a real colour pipeline, draw and write notes
on the frame, compare versions, and hand the artist a session file or a review PDF.

![Reelmark reviewing a plate: arrow, ellipse, brush and text notes on frame 1012, colour panel on the right](docs/reelmark.png)

Python and Qt (PySide6), about 9,600 lines across 59 modules, none over 500 lines,
with an automated test suite that runs headless.

## Features

**Media**
- Image sequences (detected automatically from any frame), stills and movies.
- A pure-Python DPX decoder (8, 10, 12 and 16-bit, filled method A and B, both byte
  orders), native OpenEXR reading, and an ffmpeg fallback for everything else.
- Look-ahead playback cache filled by background worker threads.

**Colour**
- OpenColorIO, with ACES 1.3 and ACES 2.0 configs bundled and extracted on demand.
- 1D/3D LUT files (`.cube`, `.3dl`, `.csp`, `.spi1d`, `.spi3d`, `.clf`, ...).
- Viewer grade: exposure, lift, gamma, gain, contrast and saturation.
- Input transforms (sRGB, Rec.709, linear, Cineon log), display transforms, and
  channel views (R, G, B, alpha, luminance).
- GPU path: the grade and the OCIO transform run in an OpenGL fragment shader,
  with an automatic fall back to the CPU path.

**Review**
- Annotation tools: brush, line, arrow, rectangle, ellipse, text and eraser, with
  undo/redo, per-frame notes and the reviewer's name and role on every note.
- A/B compare: wipe, difference or B only, with a frame offset.
- Checkerboard, letterbox and safe-area overlays; flip; full screen.
- A sketch pad for drawing ideas outside the frame.
- Timeline with frames or timecode, looping (off, repeat, ping-pong) and speed control.
- Movie soundtrack playback kept in step with the picture.

**Output**
- Save and reopen review sessions (`.rmk`, plain JSON).
- Export the current frame, every annotated frame, the sketch page, the notes as
  text, or a review PDF with one page per marked frame.

## Install and run

```bash
pip install -e ".[full]"
reelmark path/to/plate.1001.exr        # or: python -m reelmark ...
```

Requires Python 3.10+. `full` adds OpenEXR, OpenColorIO, imageio-ffmpeg and Pillow;
without them the player still runs, with fewer formats and no OCIO.

## Architecture

```
reelmark/
  media/        DPX decoder, image readers, sequence detection, media sources
  color/        transfer functions, LUTs, CPU grade, OCIO manager, bundled ACES configs
  gpu/          GLSL shaders, shader processor, offscreen OpenGL session
  playback/     look-ahead frame cache and worker threads
  annotations/  stroke model, per-frame store with undo/redo, painting
  widgets/      timeline, drawing surface, sketch pad, image canvas (split into mixins)
  panels/       colour, annotation, compare, transport and source panels
  review/       reviewer identity, movie audio, review PDF writer
  window/       main window (split into mixins), playback, sessions and exports
```

Lower layers never import upper ones: media and colour know nothing about Qt
widgets, and the window is assembled from small mixins (wiring, media, colour,
tools, playback, sessions) instead of one large class.

## Tests

```bash
pip install -e ".[full,dev]"
ruff check .
pytest
```

The suite covers the colour maths, the DPX decoder (every bit depth, both packing
methods and byte orders), sequence and movie sources, the annotation store, and
timecode parsing, and drives the real main window headless: open a sequence, step,
annotate, save and reload a session, and export a frame, a PDF and the notes.

## Author

Victor Rivas. See LICENSE.
