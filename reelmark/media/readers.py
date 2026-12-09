"""Still-image readers: EXR, DPX, OpenCV, Pillow and ffmpeg fallbacks."""

import os
import subprocess
import sys
from typing import Optional, Tuple

import numpy as np

from reelmark._optional import OPENEXR_NATIVE, Image, OpenEXR, cv2
from reelmark.constants import DEFAULT_FPS, FLOAT_IMAGE_EXTENSIONS
from reelmark.media.backends import ffmpeg_binary, subprocess_flags
from reelmark.media.dpx import DPXError, read_dpx


def system_memory_mb() -> int:
    """
    Total physical memory, in megabytes, or 0 when it cannot be determined.

    No third party dependency: the platform call is cheap and the fallback is
    a conservative guess rather than a crash.
    """
    try:
        if sys.platform.startswith("win"):
            import ctypes

            class _MemoryStatus(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            status = _MemoryStatus()
            status.dwLength = ctypes.sizeof(_MemoryStatus)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                return int(status.ullTotalPhys // (1024 * 1024))
            return 0

        pages = os.sysconf("SC_PHYS_PAGES")
        page_size = os.sysconf("SC_PAGE_SIZE")
        return int(pages * page_size // (1024 * 1024))
    except Exception:  # noqa: BLE001
        return 0


def default_cache_budget_mb() -> int:
    """
    How much memory the look ahead cache may hold.

    A fixed 2 GB was the reason full screen review fell apart: 208 frames of
    a 4K plate at screen size do not fit in it, so half the sequence stayed
    uncached and decoded live on every pass. A workstation with 128 GB can
    hold the lot, and should.
    """
    total = system_memory_mb()
    if total <= 0:
        return 2048
    return int(min(32768, max(2048, total * 0.25)))


# Channel orders OpenEXR may hand back, in the order they are looked for.
EXR_RGB_GROUPS = ("RGB", "RGBA")


EXR_RGB_SINGLES = ("R", "G", "B")


def _bgr_to_rgb(image: np.ndarray) -> np.ndarray:
    """
    OpenCV hands back BGR; the rest of the app works in RGB.

    cvtColor is used rather than fancy indexing because indexing returns a
    negative stride view. Every downstream call that wants contiguous memory
    then copies the whole frame again, which at 4K float is 100 MB of pure
    waste per frame.
    """
    if image.ndim != 3 or image.shape[2] < 3:
        return image
    if cv2 is not None and image.dtype in (np.uint8, np.uint16, np.float32):
        if image.shape[2] == 3:
            return cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
        if image.shape[2] == 4:
            return cv2.cvtColor(image, cv2.COLOR_BGRA2RGBA)
    if image.shape[2] == 3:
        return np.ascontiguousarray(image[:, :, ::-1])
    if image.shape[2] == 4:
        return np.ascontiguousarray(image[:, :, [2, 1, 0, 3]])
    return image


def read_exr_native(path: str) -> Optional[np.ndarray]:
    """
    Read an EXR through OpenEXR's own reader instead of OpenCV.

    OpenCV decodes EXR on one thread and expands half to float32 on the way
    out, so a 53 MB frame costs 106 MB of memory traffic before anything has
    been asked of it. The native reader hands back the stored half data
    untouched. Measured on a 4K three channel plate, decode to graded pixels
    went from 286 ms to 171 ms.

    Returns RGB, or None so the caller can fall back to OpenCV.
    """
    if not OPENEXR_NATIVE:
        return None
    try:
        handle = OpenEXR.File(path)
        channels = handle.channels()

        pixels = None
        for name in EXR_RGB_GROUPS:
            entry = channels.get(name)
            if entry is not None:
                pixels = entry.pixels
                break

        if pixels is None:
            planes = []
            for name in EXR_RGB_SINGLES:
                entry = channels.get(name)
                if entry is None:
                    return None
                planes.append(entry.pixels)
            pixels = np.stack(planes, axis=-1)

        if pixels is None or pixels.ndim < 2:
            return None
        if pixels.ndim == 2:
            pixels = np.repeat(pixels[:, :, None], 3, axis=2)
        if pixels.shape[2] > 4:
            pixels = pixels[:, :, :4]

        # OpenCV cannot resize float16, and every display path resizes, so the
        # widening happens once here rather than being discovered later.
        if pixels.dtype == np.float16:
            pixels = pixels.astype(np.float32)
        elif pixels.dtype == np.float64:
            pixels = pixels.astype(np.float32)

        return np.ascontiguousarray(pixels)
    except Exception:  # noqa: BLE001 - any failure means use OpenCV instead
        return None


def read_with_ffmpeg(path: str, frame: int = 0) -> Optional[np.ndarray]:
    """
    Universal fallback: decode one frame through ffmpeg.

    The frame comes back as a 16 bit PNG on the pipe, so the dimensions travel
    with the data and no separate probe is needed.
    """
    binary = ffmpeg_binary()
    if not binary or cv2 is None:
        return None
    command = [binary, "-v", "error"]
    if frame:
        command += ["-i", path, "-vf", f"select=eq(n\\,{frame})", "-frames:v", "1"]
    else:
        command += ["-i", path, "-frames:v", "1"]
    command += ["-pix_fmt", "rgb48be", "-f", "image2pipe", "-vcodec", "png", "-"]
    try:
        result = subprocess.run(command, capture_output=True, timeout=120, check=False, **subprocess_flags())
        if result.returncode != 0 or not result.stdout:
            return None
        buffer = np.frombuffer(result.stdout, dtype=np.uint8)
        image = cv2.imdecode(buffer, cv2.IMREAD_UNCHANGED)
        if image is None:
            return None
        return np.ascontiguousarray(_bgr_to_rgb(image))
    except Exception:  # noqa: BLE001
        return None


def ffprobe_binary() -> Optional[str]:
    """
    Path to ffprobe, if there is one.

    Deriving it from the ffmpeg path with a plain string replace is wrong on
    two counts. It rewrites the directory as well as the file name, so a path
    living under an imageio_ffmpeg folder is sent somewhere that does not
    exist. And the bundled imageio-ffmpeg ships ffmpeg alone, with no ffprobe
    beside it to find. Only the file name may change, and the answer is often
    simply None.
    """
    binary = ffmpeg_binary()
    if binary:
        directory, name = os.path.split(binary)
        candidate = os.path.join(directory, name.replace("ffmpeg", "ffprobe", 1))
        if os.path.exists(candidate):
            return candidate
    from shutil import which

    return which("ffprobe")


def ffprobe_stream(path: str) -> Optional[dict]:
    """Width, height, frame count and rate, via ffprobe or ffmpeg."""
    probe_binary = ffprobe_binary()
    if not probe_binary:
        return None
    command = [
        probe_binary,
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-show_entries",
        "stream=width,height,nb_frames,r_frame_rate,pix_fmt",
        "-of",
        "default=noprint_wrappers=1",
        path,
    ]
    try:
        result = subprocess.run(command, capture_output=True, timeout=30, check=False, **subprocess_flags())
        if result.returncode != 0:
            return None
        info = {}
        for line in result.stdout.decode("utf-8", "ignore").splitlines():
            if "=" in line:
                key, value = line.split("=", 1)
                info[key.strip()] = value.strip()
        rate = info.get("r_frame_rate", "24/1")
        try:
            numerator, denominator = rate.split("/")
            fps = float(numerator) / float(denominator or 1)
        except (ValueError, ZeroDivisionError):
            fps = DEFAULT_FPS

        def safe_int(value) -> int:
            try:
                return int(str(value).strip())
            except (TypeError, ValueError):
                return 0

        return {
            "width": safe_int(info.get("width")),
            "height": safe_int(info.get("height")),
            "frames": safe_int(info.get("nb_frames")),
            "fps": fps or DEFAULT_FPS,
            "pix_fmt": info.get("pix_fmt", ""),
        }
    except Exception:  # noqa: BLE001
        return None


def read_image(path: str) -> Tuple[np.ndarray, str]:
    """
    Read a still image, preserving its precision.

    Returns (image, transfer_hint). The hint is "log", "linear" or "" and is
    used to pick a sensible default input transform.
    """
    extension = os.path.splitext(path)[1].lower()

    if extension in (".dpx", ".cin"):
        try:
            return read_dpx(path)
        except (DPXError, ValueError, OSError):
            data = read_with_ffmpeg(path)
            if data is not None:
                return data, ""
            raise

    if extension == ".exr":
        native = read_exr_native(path)
        if native is not None:
            return native, "linear"

    if cv2 is not None:
        flags = cv2.IMREAD_UNCHANGED
        if extension in FLOAT_IMAGE_EXTENSIONS:
            flags = cv2.IMREAD_UNCHANGED | cv2.IMREAD_ANYDEPTH | cv2.IMREAD_ANYCOLOR
        image = cv2.imread(path, flags)
        if image is not None:
            if image.dtype == np.float64:
                image = image.astype(np.float32)
            return _bgr_to_rgb(image), ("linear" if extension in FLOAT_IMAGE_EXTENSIONS else "")

    if Image is not None:
        try:
            with Image.open(path) as handle:
                handle.load()
                if handle.mode in ("I;16", "I;16B", "I;16L"):
                    array = np.array(handle, dtype=np.uint16)
                    array = np.repeat(array[:, :, None], 3, axis=2)
                else:
                    array = np.array(handle.convert("RGBA" if "A" in handle.mode else "RGB"))
                return array, ""
        except Exception:  # noqa: BLE001
            pass

    data = read_with_ffmpeg(path)
    if data is not None:
        return data, ""

    raise IOError(f"No backend could read {os.path.basename(path)}")


def describe_depth(image: np.ndarray) -> str:
    """Human readable bit depth for the heads up display."""
    if image is None:
        return "-"
    if image.dtype == np.uint8:
        return "8 bit"
    if image.dtype == np.uint16:
        return "16 bit"
    if image.dtype in (np.float16,):
        return "16 bit half"
    if image.dtype in (np.float32, np.float64):
        return "32 bit float"
    return str(image.dtype)
