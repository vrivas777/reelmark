"""Optional third-party backends, imported once and shared by the whole package."""

import os

# Must be set before OpenCV is imported, or EXR reading stays disabled.
os.environ.setdefault("OPENCV_IO_ENABLE_OPENEXR", "1")


try:
    from PySide6 import QtMultimedia

    QTMULTIMEDIA = True
except ImportError:  # pragma: no cover - sound is optional
    QtMultimedia = None
    QTMULTIMEDIA = False


try:
    import OpenEXR

    OPENEXR_NATIVE = True
except ImportError:  # pragma: no cover - optional accelerator
    OpenEXR = None
    OPENEXR_NATIVE = False


try:
    import cv2
except ImportError:  # pragma: no cover
    cv2 = None


try:
    from PIL import Image
except ImportError:  # pragma: no cover
    Image = None
