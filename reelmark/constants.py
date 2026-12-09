"""Application identity, supported formats, colour and annotation defaults."""

APP_NAME = "Reelmark"


APP_SHORT = "RMK"


APP_VERSION = "1.0.0"


ORG_NAME = "Reelmark"


SESSION_EXTENSION = ".rmk"


# Still image extensions, grouped by the precision they usually carry.
FLOAT_IMAGE_EXTENSIONS = {".exr", ".hdr", ".pfm"}


INTEGER_IMAGE_EXTENSIONS = {
    ".dpx",
    ".cin",
    ".tif",
    ".tiff",
    ".png",
    ".jpg",
    ".jpeg",
    ".jpe",
    ".tga",
    ".bmp",
    ".webp",
    ".ppm",
    ".pgm",
    ".pnm",
    ".sgi",
    ".rgb",
    ".rgba",
    ".jp2",
    ".ras",
}


IMAGE_EXTENSIONS = FLOAT_IMAGE_EXTENSIONS | INTEGER_IMAGE_EXTENSIONS


MOVIE_EXTENSIONS = {
    ".mov",
    ".mp4",
    ".m4v",
    ".mxf",
    ".avi",
    ".mkv",
    ".webm",
    ".mpg",
    ".mpeg",
    ".m2v",
    ".wmv",
    ".r3d",
    ".braw",
    ".prores",
    ".dnxhd",
}


ALL_EXTENSIONS = IMAGE_EXTENSIONS | MOVIE_EXTENSIONS


def file_filter() -> str:
    """Qt file dialog filter string covering every supported extension."""
    every = " ".join(f"*{ext}" for ext in sorted(ALL_EXTENSIONS))
    images = " ".join(f"*{ext}" for ext in sorted(IMAGE_EXTENSIONS))
    movies = " ".join(f"*{ext}" for ext in sorted(MOVIE_EXTENSIONS))
    return f"All supported media ({every});;Image files ({images});;Movie files ({movies});;All files (*)"


# Input transforms decide how file values are taken into linear working space.
INPUT_TRANSFORMS = ["Auto", "sRGB", "Rec.709", "Linear", "Cineon Log"]


# Display transforms encode linear values for the monitor.
DISPLAY_TRANSFORMS = ["sRGB", "Rec.709", "Gamma 2.2", "Gamma 2.4", "Linear"]


CHANNEL_VIEWS = ["RGB", "Red", "Green", "Blue", "Alpha", "Luminance"]


# Grade parameter ranges, shared by the sliders and by clamping.
GRADE_RANGES = {
    "exposure": (-8.0, 8.0, 0.0),
    "contrast": (0.0, 4.0, 1.0),
    "saturation": (0.0, 4.0, 1.0),
    "gamma": (0.1, 4.0, 1.0),
    "lift": (-0.5, 0.5, 0.0),
    "gain": (0.0, 4.0, 1.0),
}


CONTRAST_PIVOT = 0.18


LUMA_COEFFICIENTS = (0.2126, 0.7152, 0.0722)


# Size of the per-channel lookup table used for 16-bit and float sources.
LUT_SIZE_HIGH = 4096


# Highlight headroom, in scene-linear units, that the LUT domain covers.
LUT_DOMAIN_MAX = 16.0


DEFAULT_FPS = 24.0


COMMON_FPS = [23.976, 24.0, 25.0, 29.97, 30.0, 48.0, 50.0, 59.94, 60.0]


ANNOTATION_TOOLS = ["Brush", "Line", "Arrow", "Rectangle", "Ellipse", "Text", "Eraser"]


ANNOTATION_COLORS = [
    "#ff3b30",
    "#ffcc00",
    "#3fc8c3",
    "#4cd964",
    "#ffffff",
    "#000000",
    "#ff2d95",
    "#5aa9ff",
]


DEFAULT_ANNOTATION_COLOR = "#ff3b30"


DEFAULT_BRUSH_WIDTH = 4.0


BRUSH_WIDTH_RANGE = (1.0, 48.0)
