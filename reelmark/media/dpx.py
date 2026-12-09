"""Pure-Python DPX decoder (8, 10, 12 and 16-bit; filled method A and B)."""

import struct
from typing import Tuple

import numpy as np

DPX_MAGIC_BE = b"SDPX"


DPX_MAGIC_LE = b"XPDS"


# Descriptor codes we understand.
DPX_DESCRIPTOR_LUMA = 6


DPX_DESCRIPTOR_RGB = 50


DPX_DESCRIPTOR_RGBA = 51


class DPXError(Exception):
    """Raised when a DPX file uses a layout the native reader cannot handle."""


def read_dpx(path: str) -> Tuple[np.ndarray, str]:
    """
    Decode a DPX or Cineon file.

    Returns (image, transfer) where image is uint8 or uint16 RGB and transfer
    is a hint such as "log" or "linear" taken from the file header.
    """
    with open(path, "rb") as handle:
        header = handle.read(2048)
        if len(header) < 1664:
            raise DPXError("File is too short to be a DPX")

        magic = header[:4]
        if magic == DPX_MAGIC_BE:
            endian = ">"
        elif magic == DPX_MAGIC_LE:
            endian = "<"
        else:
            raise DPXError("Not a DPX file")

        (image_offset,) = struct.unpack(endian + "I", header[4:8])
        (width,) = struct.unpack(endian + "I", header[772:776])
        (height,) = struct.unpack(endian + "I", header[776:780])

        descriptor = header[800]
        transfer_code = header[801]
        bit_size = header[803]
        (packing,) = struct.unpack(endian + "H", header[804:806])
        (encoding,) = struct.unpack(endian + "H", header[806:808])

        if encoding != 0:
            raise DPXError("RLE encoded DPX is not supported by the native reader")

        if descriptor == DPX_DESCRIPTOR_RGB:
            channels = 3
        elif descriptor == DPX_DESCRIPTOR_RGBA:
            channels = 4
        elif descriptor == DPX_DESCRIPTOR_LUMA:
            channels = 1
        else:
            raise DPXError(f"Unsupported DPX descriptor {descriptor}")

        handle.seek(image_offset)
        payload = handle.read()

    if bit_size == 8:
        expected = width * height * channels
        data = np.frombuffer(payload, dtype=np.uint8, count=expected)
        image = data.reshape(height, width, channels)

    elif bit_size == 16:
        expected = width * height * channels
        data = np.frombuffer(payload, dtype=endian + "u2", count=expected)
        image = data.reshape(height, width, channels).astype(np.uint16)

    elif bit_size == 10:
        if packing not in (1, 2):
            raise DPXError("Only filled 10 bit DPX (method A or B) is supported")
        if channels not in (3, 4):
            raise DPXError("10 bit DPX must be RGB or RGBA")
        samples = width * height * channels
        words_needed = (samples + 2) // 3
        words = np.frombuffer(payload, dtype=endian + "u4", count=words_needed)
        if packing == 1:
            # Method A: 2 padding bits in the least significant position.
            first = (words >> 22) & 0x3FF
            second = (words >> 12) & 0x3FF
            third = (words >> 2) & 0x3FF
        else:
            # Method B: padding in the most significant position.
            first = (words >> 20) & 0x3FF
            second = (words >> 10) & 0x3FF
            third = words & 0x3FF
        interleaved = np.empty(words_needed * 3, dtype=np.uint16)
        interleaved[0::3] = first
        interleaved[1::3] = second
        interleaved[2::3] = third
        image = interleaved[:samples].reshape(height, width, channels)
        # Promote 10 bit to the full 16 bit range.
        image = (image.astype(np.uint32) * 65535 // 1023).astype(np.uint16)

    elif bit_size == 12:
        if packing not in (1, 2):
            raise DPXError("Only filled 12 bit DPX (method A or B) is supported")
        samples = width * height * channels
        data = np.frombuffer(payload, dtype=endian + "u2", count=samples)
        # Method A pads the 4 spare bits at the least significant end, method B
        # at the most significant end.
        values = (data >> 4) if packing == 1 else (data & 0x0FFF)
        image = values.reshape(height, width, channels)
        image = (image.astype(np.uint32) * 65535 // 4095).astype(np.uint16)

    else:
        raise DPXError(f"Unsupported DPX bit depth {bit_size}")

    if channels == 1:
        image = np.repeat(image, 3, axis=2)

    transfer = {1: "density", 2: "linear", 3: "log"}.get(transfer_code, "unspecified")
    return np.ascontiguousarray(image), transfer
