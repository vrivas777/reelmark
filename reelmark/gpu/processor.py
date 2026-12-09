"""Renders graded frames through an OpenGL fragment shader."""

from typing import Optional, Tuple

import numpy as np
from PySide6 import QtGui

from reelmark.gpu.shaders import (
    OPENGL_IMPORTED,
    VERTEX_SHADER,
    QOpenGLShader,
    QOpenGLShaderProgram,
    build_fragment_source,
)
from reelmark.media.factory import ocio


class GpuColorProcessor:
    """
    Renders a graded frame through a fragment shader and reads it back.

    Create one, call `initialize()` from a thread that owns a current OpenGL
    context (the viewer does this from `initializeGL`), then call `process()`
    per frame. Any failure flips `available` to False and fills `status`.
    """

    def __init__(self):
        self.available = False
        self.status = "not initialised"
        self.renderer = ""
        self.gl_version = ""
        self.shader_log = ""

        self._program: Optional["QOpenGLShaderProgram"] = None
        self._fbo = None
        self._texture = None
        self._vao = None
        self._vbo = None
        self._ocio_key = None
        self._ocio_textures = []
        self._texture_size: Tuple[int, int] = (0, 0)
        self._texture_format = None
        self._fbo_size: Tuple[int, int] = (0, 0)

    # -- setup ------------------------------------------------------------
    def initialize(self, ocio_shader=None) -> bool:
        """Compile the program against the current context."""
        if not OPENGL_IMPORTED:
            self.status = "PySide6.QtOpenGL is not available in this build"
            self.available = False
            return False

        context = QtGui.QOpenGLContext.currentContext()
        if context is None:
            self.status = "no current OpenGL context"
            self.available = False
            return False

        try:
            functions = context.functions()
            self.gl_version = f"{context.format().majorVersion()}.{context.format().minorVersion()}"
            try:
                raw = functions.glGetString(0x1F01)
                if isinstance(raw, bytes):
                    raw = raw.decode("utf-8", "ignore")
                self.renderer = raw or ""
            except Exception:  # noqa: BLE001
                self.renderer = ""
        except Exception as error:  # noqa: BLE001
            self.status = f"context query failed: {error}"
            self.available = False
            return False

        return self._build_program(ocio_shader)

    def _build_program(self, ocio_shader=None) -> bool:
        declaration, call = "", ""
        if ocio_shader is not None:
            declaration, call = ocio_shader

        try:
            program = QOpenGLShaderProgram()
            if not program.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Vertex, VERTEX_SHADER):
                self.shader_log = program.log()
                self.status = f"vertex shader failed: {self.shader_log[:200]}"
                self.available = False
                return False
            fragment = build_fragment_source(declaration, call)
            if not program.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Fragment, fragment):
                self.shader_log = program.log()
                self.status = f"fragment shader failed: {self.shader_log[:200]}"
                self.available = False
                return False
            if not program.link():
                self.shader_log = program.log()
                self.status = f"shader link failed: {self.shader_log[:200]}"
                self.available = False
                return False
        except Exception as error:  # noqa: BLE001
            self.status = f"shader build raised: {error}"
            self.available = False
            return False

        self._program = program
        self.available = True
        self.status = f"ready (OpenGL {self.gl_version})"
        return True

    # -- OCIO -------------------------------------------------------------
    @staticmethod
    def ocio_shader_parts(processor) -> Optional[Tuple[str, str, list]]:
        """
        Ask OCIO for GLSL plus the LUT textures the shader needs.

        Returns (declaration, call, textures) or None. Textures are described
        as dictionaries so the upload step stays free of OCIO types.
        """
        if ocio is None or processor is None:
            return None
        try:
            description = ocio.GpuShaderDesc.CreateShaderDesc(language=ocio.GPU_LANGUAGE_GLSL_1_3)
            processor.getDefaultGPUProcessor().extractGpuShaderInfo(description)

            # Each Texture carries its own values; there is no lookup by index.
            textures = []
            for index, info in enumerate(description.getTextures()):
                textures.append(
                    {
                        "kind": "1d",
                        "index": index,
                        "sampler": info.samplerName,
                        "width": int(info.width),
                        "height": int(info.height),
                        "channel": str(info.channel),
                        "values": np.asarray(info.getValues(), dtype=np.float32),
                    }
                )
            for index, info in enumerate(description.get3DTextures()):
                textures.append(
                    {
                        "kind": "3d",
                        "index": index,
                        "sampler": info.samplerName,
                        "edge": int(info.edgeLen),
                        "values": np.asarray(info.getValues(), dtype=np.float32),
                    }
                )

            declaration = description.getShaderText()
            function = description.getFunctionName()
            call = f"colour = {function}(vec4(colour, 1.0)).rgb;"
            return declaration, call, textures
        except Exception:  # noqa: BLE001
            return None

    # -- rendering --------------------------------------------------------
    def process(self, image: np.ndarray, uniforms: dict) -> Optional[np.ndarray]:
        """
        Grade one display sized frame. Returns 8-bit RGB, or None on failure.
        """
        if not self.available or self._program is None:
            return None
        try:
            return self._render(image, uniforms)
        except Exception as error:  # noqa: BLE001
            self.status = f"render failed, falling back to CPU: {error}"
            self.available = False
            return None

    def _render(self, image: np.ndarray, uniforms: dict) -> Optional[np.ndarray]:
        height, width = image.shape[:2]
        context = QtGui.QOpenGLContext.currentContext()
        if context is None:
            self.status = "context lost"
            self.available = False
            return None
        functions = context.functions()

        self._ensure_texture(image)
        self._ensure_fbo(width, height)

        self._fbo.bind()
        functions.glViewport(0, 0, width, height)
        functions.glDisable(0x0BE2)  # GL_BLEND
        functions.glClearColor(0.0, 0.0, 0.0, 1.0)
        functions.glClear(0x00004000)  # GL_COLOR_BUFFER_BIT

        program = self._program
        program.bind()
        for name, value in uniforms.items():
            if isinstance(value, bool):
                program.setUniformValue1i(name, 1 if value else 0)
            elif isinstance(value, int):
                program.setUniformValue1i(name, value)
            else:
                program.setUniformValue1f(name, float(value))

        functions.glActiveTexture(0x84C0)  # GL_TEXTURE0
        self._texture.bind()
        program.setUniformValue1i("source", 0)

        unit = 1
        for entry in self._ocio_textures:
            functions.glActiveTexture(0x84C0 + unit)
            entry["object"].bind()
            program.setUniformValue1i(entry["sampler"], unit)
            unit += 1

        self._draw_quad(program, functions)

        program.release()
        # toImage flips by default, because it assumes it is handing a
        # bottom-up GL buffer to a top-down painter. The shader already wrote
        # the rows the right way up, so asking for the flip returned an upside
        # down frame.
        result = self._fbo.toImage(False)
        self._fbo.release()

        if result.isNull():
            return None
        result = result.convertToFormat(QtGui.QImage.Format.Format_RGB888)
        stride = result.bytesPerLine()
        buffer = np.frombuffer(result.constBits(), dtype=np.uint8, count=stride * height)
        if stride != width * 3:
            buffer = buffer.reshape(height, stride)[:, : width * 3]
        return np.ascontiguousarray(buffer.reshape(height, width, 3))

    def _draw_quad(self, program, functions) -> None:
        """
        Draw the full screen triangle.

        Core profile refuses a draw call without a bound vertex array object,
        even when the shader reads no attributes, so an empty one is kept.
        """
        self._ensure_vao()
        if self._vao is not None:
            self._vao.bind()
        functions.glDrawArrays(0x0004, 0, 3)  # GL_TRIANGLES
        if self._vao is not None:
            self._vao.release()

    def _ensure_vao(self) -> None:
        if self._vao is not None:
            return
        try:
            from PySide6.QtOpenGL import QOpenGLVertexArrayObject

            vao = QOpenGLVertexArrayObject()
            if vao.create():
                self._vao = vao
        except Exception:  # noqa: BLE001
            self._vao = None

    def _ensure_texture(self, image: np.ndarray) -> None:
        """Upload the frame, recreating the texture when the shape changes."""
        from PySide6.QtOpenGL import QOpenGLTexture

        height, width = image.shape[:2]
        if image.dtype == np.uint8:
            data = np.ascontiguousarray(image)
            pixel_type = QOpenGLTexture.PixelType.UInt8
            internal = QOpenGLTexture.TextureFormat.RGB8_UNorm
        elif image.dtype == np.uint16:
            data = np.ascontiguousarray(image)
            pixel_type = QOpenGLTexture.PixelType.UInt16
            internal = QOpenGLTexture.TextureFormat.RGB16_UNorm
        else:
            data = np.ascontiguousarray(image, dtype=np.float32)
            pixel_type = QOpenGLTexture.PixelType.Float32
            internal = QOpenGLTexture.TextureFormat.RGB32F

        # The internal format has to be rebuilt when the depth changes, not
        # only when the size does. Opening a movie after a sequence pushed
        # 8 bit bytes into a 32 bit float texture and drew garbage.
        if self._texture is None or self._texture_size != (width, height) or self._texture_format != internal:
            if self._texture is not None:
                self._texture.destroy()
            texture = QOpenGLTexture(QOpenGLTexture.Target.Target2D)
            texture.setFormat(internal)
            texture.setSize(width, height)
            texture.setMinificationFilter(QOpenGLTexture.Filter.Linear)
            texture.setMagnificationFilter(QOpenGLTexture.Filter.Linear)
            texture.setWrapMode(QOpenGLTexture.WrapMode.ClampToEdge)
            texture.allocateStorage()
            self._texture = texture
            self._texture_size = (width, height)
            self._texture_format = internal

        # GL_UNPACK_ALIGNMENT defaults to 4. Three channel rows whose width is
        # not a multiple of four then get read as if they were padded, and
        # every row after the first slides sideways: the picture comes out
        # sheared and hatched. Fitted playback happened to survive because the
        # fitted width is rounded to four; any zoom or crop did not.
        context = QtGui.QOpenGLContext.currentContext()
        if context is not None:
            context.functions().glPixelStorei(0x0CF5, 1)  # GL_UNPACK_ALIGNMENT

        self._texture.setData(QOpenGLTexture.PixelFormat.RGB, pixel_type, data.tobytes())

    def _ensure_fbo(self, width: int, height: int) -> None:
        from PySide6.QtOpenGL import (
            QOpenGLFramebufferObject,
            QOpenGLFramebufferObjectFormat,
        )

        if self._fbo is not None and self._fbo_size == (width, height):
            return
        fbo_format = QOpenGLFramebufferObjectFormat()
        fbo_format.setAttachment(QOpenGLFramebufferObject.Attachment.NoAttachment)
        self._fbo = QOpenGLFramebufferObject(width, height, fbo_format)
        self._fbo_size = (width, height)

    def upload_ocio_textures(self, textures: list) -> bool:
        """Create GL textures for the LUTs the OCIO shader samples."""
        from PySide6.QtOpenGL import QOpenGLTexture

        self._release_ocio_textures()
        try:
            for entry in textures:
                if entry["kind"] == "3d":
                    edge = int(entry["edge"])
                    texture = QOpenGLTexture(QOpenGLTexture.Target.Target3D)
                    texture.setFormat(QOpenGLTexture.TextureFormat.RGB32F)
                    texture.setSize(edge, edge, edge)
                    texture.setMinificationFilter(QOpenGLTexture.Filter.Linear)
                    texture.setMagnificationFilter(QOpenGLTexture.Filter.Linear)
                    texture.setWrapMode(QOpenGLTexture.WrapMode.ClampToEdge)
                    texture.allocateStorage()
                    texture.setData(
                        QOpenGLTexture.PixelFormat.RGB,
                        QOpenGLTexture.PixelType.Float32,
                        entry["values"].tobytes(),
                    )
                else:
                    width = int(entry["width"])
                    height = int(entry.get("height", 1) or 1)
                    target = QOpenGLTexture.Target.Target1D if height <= 1 else QOpenGLTexture.Target.Target2D
                    texture = QOpenGLTexture(target)
                    channels = "RGB" if "RGB" in entry.get("channel", "RGB") else "RED"
                    texture.setFormat(
                        QOpenGLTexture.TextureFormat.RGB32F
                        if channels == "RGB"
                        else QOpenGLTexture.TextureFormat.R32F
                    )
                    if target == QOpenGLTexture.Target.Target1D:
                        texture.setSize(width)
                    else:
                        texture.setSize(width, height)
                    texture.setMinificationFilter(QOpenGLTexture.Filter.Linear)
                    texture.setMagnificationFilter(QOpenGLTexture.Filter.Linear)
                    texture.setWrapMode(QOpenGLTexture.WrapMode.ClampToEdge)
                    texture.allocateStorage()
                    texture.setData(
                        QOpenGLTexture.PixelFormat.RGB
                        if channels == "RGB"
                        else QOpenGLTexture.PixelFormat.Red,
                        QOpenGLTexture.PixelType.Float32,
                        entry["values"].tobytes(),
                    )
                entry["object"] = texture
                self._ocio_textures.append(entry)
            return True
        except Exception as error:  # noqa: BLE001
            self.status = f"OCIO texture upload failed: {error}"
            self._release_ocio_textures()
            return False

    def _release_ocio_textures(self) -> None:
        for entry in self._ocio_textures:
            try:
                entry["object"].destroy()
            except Exception:  # noqa: BLE001
                pass
        self._ocio_textures = []

    def release(self) -> None:
        self._texture_format = None
        self._texture_size = (0, 0)
        self._release_ocio_textures()
        for attribute in ("_texture",):
            item = getattr(self, attribute, None)
            if item is not None:
                try:
                    item.destroy()
                except Exception:  # noqa: BLE001
                    pass
                setattr(self, attribute, None)
        self._fbo = None
        self._program = None
        self.available = False
