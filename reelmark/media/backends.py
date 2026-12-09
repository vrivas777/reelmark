"""Detection of the image and video decoding backends available."""

import subprocess
import sys
from typing import Dict, Optional

from reelmark._optional import Image, cv2


def subprocess_flags() -> dict:
    """
    Keyword arguments that keep a child process from opening a console.

    Without this every ffmpeg call flashes a black command window on Windows.
    Reading a DPX sequence falls back to ffmpeg per frame, and with sixteen
    cache workers that is sixteen windows on screen at once.
    """
    if not sys.platform.startswith("win"):
        return {}
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = subprocess.SW_HIDE
    return {
        "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
        "startupinfo": startup,
    }


def ffmpeg_binary() -> Optional[str]:
    """Path to an ffmpeg executable, preferring the bundled one."""
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:  # noqa: BLE001
        pass
    from shutil import which

    return which("ffmpeg")


def backend_report() -> Dict[str, bool]:
    """What this installation can actually do, for the About dialog."""
    return {
        "OpenCV (EXR, HDR, TIFF, PNG, movies)": cv2 is not None,
        "Pillow (fallback stills)": Image is not None,
        "ffmpeg (universal fallback)": ffmpeg_binary() is not None,
        "Native DPX / Cineon decoder": True,
    }
