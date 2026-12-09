"""GLSL shader sources for GPU colour processing."""

from reelmark.constants import CONTRAST_PIVOT, LUMA_COEFFICIENTS

try:
    from PySide6.QtOpenGL import QOpenGLShader, QOpenGLShaderProgram  # noqa: F401

    OPENGL_IMPORTED = True
except ImportError:  # pragma: no cover
    OPENGL_IMPORTED = False


try:
    import PyOpenColorIO as ocio
except ImportError:  # pragma: no cover
    ocio = None


# The full screen triangle is generated from gl_VertexID, so there are no
# vertex buffers and no attribute arrays to bind. That removes the whole class
# of binding errors and works identically on every driver.
VERTEX_SHADER = """
#version 330 core
out vec2 texCoord;
void main()
{
    vec2 corner = vec2(float((gl_VertexID << 1) & 2), float(gl_VertexID & 2));
    texCoord = corner;
    gl_Position = vec4(corner * 2.0 - 1.0, 0.0, 1.0);
}
"""


# The fragment shader mirrors the CPU pipeline exactly, so switching backends
# does not change the picture. `%OCIO_DECLARATION%` and `%OCIO_CALL%` are
# replaced with what OpenColorIO generates, or with nothing at all.
FRAGMENT_SHADER = """
#version 330 core
in vec2 texCoord;
out vec4 fragColor;

uniform sampler2D source;
uniform float exposure;
uniform float contrast;
uniform float saturation;
uniform float gammaValue;
uniform float lift;
uniform float gain;
uniform int inputTransform;    // 0 linear, 1 sRGB, 2 Rec709, 3 Cineon
uniform int displayTransform;  // 0 sRGB, 1 Rec709, 2 g2.2, 3 g2.4, 4 linear
uniform int channelView;       // 0 rgb, 1 r, 2 g, 3 b, 4 alpha, 5 luma
uniform int flipY;
uniform int useOcio;

%OCIO_DECLARATION%

const vec3 LUMA = vec3(%LUMA_R%, %LUMA_G%, %LUMA_B%);
const float PIVOT = %PIVOT%;

vec3 srgbToLinear(vec3 c)
{
    bvec3 low = lessThanEqual(c, vec3(0.04045));
    vec3 lo = c / 12.92;
    vec3 hi = pow(max(c + 0.055, vec3(0.0)) / 1.055, vec3(2.4));
    return mix(hi, lo, vec3(low));
}

vec3 rec709ToLinear(vec3 c)
{
    bvec3 low = lessThan(c, vec3(0.081));
    vec3 lo = c / 4.5;
    vec3 hi = pow(max(c + 0.099, vec3(0.0)) / 1.099, vec3(1.0 / 0.45));
    return mix(hi, lo, vec3(low));
}

vec3 cineonToLinear(vec3 c)
{
    vec3 code = c * 1023.0;
    float gainValue = 1.0 / (1.0 - pow(10.0, (95.0 - 685.0) * 0.002 / 0.6));
    float offset = gainValue - 1.0;
    return max(pow(vec3(10.0), (code - 685.0) * 0.002 / 0.6) * gainValue - offset, vec3(0.0));
}

vec3 linearToSrgb(vec3 c)
{
    c = max(c, vec3(0.0));
    bvec3 low = lessThanEqual(c, vec3(0.0031308));
    vec3 lo = c * 12.92;
    vec3 hi = 1.055 * pow(c, vec3(1.0 / 2.4)) - 0.055;
    return mix(hi, lo, vec3(low));
}

vec3 linearToRec709(vec3 c)
{
    c = max(c, vec3(0.0));
    bvec3 low = lessThan(c, vec3(0.018));
    vec3 lo = c * 4.5;
    vec3 hi = 1.099 * pow(c, vec3(0.45)) - 0.099;
    return mix(hi, lo, vec3(low));
}

void main()
{
    vec2 uv = texCoord;
    if (flipY == 1) {
        uv.y = 1.0 - uv.y;
    }
    vec4 texel = texture(source, uv);
    vec3 colour = texel.rgb;

    if (inputTransform == 1) {
        colour = srgbToLinear(colour);
    } else if (inputTransform == 2) {
        colour = rec709ToLinear(colour);
    } else if (inputTransform == 3) {
        colour = cineonToLinear(colour);
    }

    colour *= exp2(exposure);
    colour = colour * gain + vec3(lift);
    colour = max(colour, vec3(0.0));

    if (abs(contrast - 1.0) > 1e-6) {
        colour = PIVOT * pow(max(colour, vec3(0.0)) / PIVOT, vec3(contrast));
    }
    if (abs(gammaValue - 1.0) > 1e-6) {
        colour = pow(max(colour, vec3(0.0)), vec3(1.0 / gammaValue));
    }

    if (useOcio == 1) {
        %OCIO_CALL%
    } else if (displayTransform == 0) {
        colour = linearToSrgb(colour);
    } else if (displayTransform == 1) {
        colour = linearToRec709(colour);
    } else if (displayTransform == 2) {
        colour = pow(max(colour, vec3(0.0)), vec3(1.0 / 2.2));
    } else if (displayTransform == 3) {
        colour = pow(max(colour, vec3(0.0)), vec3(1.0 / 2.4));
    }

    if (abs(saturation - 1.0) > 1e-6) {
        float luma = dot(colour, LUMA);
        colour = mix(vec3(luma), colour, saturation);
    }

    if (channelView == 1) {
        colour = vec3(colour.r);
    } else if (channelView == 2) {
        colour = vec3(colour.g);
    } else if (channelView == 3) {
        colour = vec3(colour.b);
    } else if (channelView == 4) {
        colour = vec3(texel.a);
    } else if (channelView == 5) {
        colour = vec3(dot(colour, LUMA));
    }

    fragColor = vec4(clamp(colour, 0.0, 1.0), 1.0);
}
"""


INPUT_TRANSFORM_CODES = {"Linear": 0, "sRGB": 1, "Rec.709": 2, "Cineon Log": 3}


DISPLAY_TRANSFORM_CODES = {
    "sRGB": 0,
    "Rec.709": 1,
    "Gamma 2.2": 2,
    "Gamma 2.4": 3,
    "Linear": 4,
}


CHANNEL_CODES = {"RGB": 0, "Red": 1, "Green": 2, "Blue": 3, "Alpha": 4, "Luminance": 5}


def build_fragment_source(ocio_declaration: str = "", ocio_call: str = "") -> str:
    """Fill in the OCIO slots and the constants."""
    source = FRAGMENT_SHADER
    source = source.replace("%OCIO_DECLARATION%", ocio_declaration)
    source = source.replace("%OCIO_CALL%", ocio_call or "colour = linearToSrgb(colour);")
    source = source.replace("%LUMA_R%", f"{LUMA_COEFFICIENTS[0]:.6f}")
    source = source.replace("%LUMA_G%", f"{LUMA_COEFFICIENTS[1]:.6f}")
    source = source.replace("%LUMA_B%", f"{LUMA_COEFFICIENTS[2]:.6f}")
    source = source.replace("%PIVOT%", f"{CONTRAST_PIVOT:.6f}")
    return source
