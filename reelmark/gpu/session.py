"""Owns the offscreen OpenGL context and reports GPU diagnostics."""

from PySide6 import QtGui

from reelmark.gpu.processor import GpuColorProcessor
from reelmark.gpu.shaders import (
    CHANNEL_CODES,
    DISPLAY_TRANSFORM_CODES,
    INPUT_TRANSFORM_CODES,
    OPENGL_IMPORTED,
)
from reelmark.media.factory import ocio


def uniforms_for(params, flip_y: bool = False, use_ocio: bool = False, source_is_float: bool = True) -> dict:
    """
    Translate grade parameters into shader uniforms.

    `Auto` resolves the same way as on the CPU: linear for float sources, sRGB
    for integer ones. Getting this wrong washes out every 8-bit movie.
    """
    input_name = params.input_transform
    if input_name == "Auto":
        input_name = "Linear" if source_is_float else "sRGB"
    return {
        "exposure": float(params.exposure),
        "contrast": float(params.contrast),
        "saturation": float(params.saturation),
        "gammaValue": float(params.gamma),
        "lift": float(params.lift),
        "gain": float(params.gain),
        "inputTransform": INPUT_TRANSFORM_CODES.get(input_name, 0),
        "displayTransform": DISPLAY_TRANSFORM_CODES.get(params.display_transform, 0),
        "channelView": CHANNEL_CODES.get(params.channel, 0),
        "flipY": 1 if flip_y else 0,
        "useOcio": 1 if use_ocio else 0,
    }


class GpuSession:
    """
    Owns an offscreen OpenGL context so a plain widget can use the shader.

    The viewer canvas is an ordinary QWidget, which keeps the annotation and
    export paths simple. The context lives here instead, is made current only
    around a frame, and any failure permanently disables the session.
    """

    def __init__(self):
        self.processor = GpuColorProcessor()
        self.surface = None
        self.context = None
        self.enabled = False
        self.status = "not started"

    def start(self) -> bool:
        """Create the context and compile the default program."""
        if not OPENGL_IMPORTED:
            self.status = "PySide6.QtOpenGL is not available"
            return False
        try:
            surface_format = QtGui.QSurfaceFormat()
            surface_format.setVersion(3, 3)
            surface_format.setProfile(QtGui.QSurfaceFormat.OpenGLContextProfile.CoreProfile)

            surface = QtGui.QOffscreenSurface()
            surface.setFormat(surface_format)
            surface.create()
            if not surface.isValid():
                self.status = "offscreen surface could not be created"
                return False

            context = QtGui.QOpenGLContext()
            context.setFormat(surface_format)
            if not context.create():
                self.status = "OpenGL 3.3 context could not be created"
                return False
            if not context.makeCurrent(surface):
                self.status = "context could not be made current"
                return False

            self.surface, self.context = surface, context
            ok = self.processor.initialize()
            self.status = self.processor.status
            context.doneCurrent()
            self.enabled = ok
            return ok
        except Exception as error:  # noqa: BLE001
            self.status = f"GPU start raised: {error}"
            self.enabled = False
            return False

    def set_ocio_processor(self, processor) -> bool:
        """Recompile the shader with an OCIO transform baked in."""
        if not self.enabled or self.context is None:
            return False
        parts = GpuColorProcessor.ocio_shader_parts(processor)
        if parts is None:
            return False
        declaration, call, textures = parts
        try:
            self.context.makeCurrent(self.surface)
            ok = self.processor._build_program((declaration, call))
            if ok:
                ok = self.processor.upload_ocio_textures(textures)
            self.status = self.processor.status
            return ok
        except Exception as error:  # noqa: BLE001
            self.status = f"OCIO shader failed: {error}"
            return False
        finally:
            try:
                self.context.doneCurrent()
            except Exception:  # noqa: BLE001
                pass

    def process(self, image, uniforms):
        """Grade a frame, returning None whenever the CPU should take over."""
        if not self.enabled or self.context is None:
            return None
        try:
            if not self.context.makeCurrent(self.surface):
                self.enabled = False
                self.status = "context lost"
                return None
            result = self.processor.process(image, uniforms)
            if result is None:
                self.enabled = self.processor.available
                self.status = self.processor.status
            return result
        except Exception as error:  # noqa: BLE001
            self.enabled = False
            self.status = f"GPU processing stopped: {error}"
            return None
        finally:
            try:
                self.context.doneCurrent()
            except Exception:  # noqa: BLE001
                pass

    def stop(self) -> None:
        if self.context is not None and self.surface is not None:
            try:
                self.context.makeCurrent(self.surface)
                self.processor.release()
                self.context.doneCurrent()
            except Exception:  # noqa: BLE001
                pass
        self.context = None
        self.surface = None
        self.enabled = False


def describe_environment(session=None) -> dict:
    """
    What the diagnostics dialog reports.

    A session is passed in because the context is only current while a frame is
    being processed; asking the thread for a current context from a dialog
    always answers no, which looks like a failure and is not one.
    """
    report = {
        "QtOpenGL module": OPENGL_IMPORTED,
        "PyOpenColorIO": ocio is not None,
    }
    if session is not None:
        report["Context created"] = session.context is not None
        report["Shader ready"] = session.processor.available
        if session.processor.gl_version:
            report["OpenGL version"] = session.processor.gl_version
        if session.processor.renderer:
            report["Renderer"] = session.processor.renderer
    return report
