"""The DPX decoder against files written to the SMPTE 268M layout."""

import struct

import numpy as np
import pytest

from reelmark.media.dpx import DPX_DESCRIPTOR_RGB, DPXError, read_dpx

WIDTH, HEIGHT, OFFSET = 4, 2, 2048


def write_dpx(path, samples: np.ndarray, bit_size: int, packing: int, endian: str = ">") -> None:
    """Write a minimal RGB DPX holding `samples` (H x W x 3, integer code values)."""
    header = bytearray(OFFSET)
    header[0:4] = b"SDPX" if endian == ">" else b"XPDS"
    header[4:8] = struct.pack(endian + "I", OFFSET)
    header[772:776] = struct.pack(endian + "I", WIDTH)
    header[776:780] = struct.pack(endian + "I", HEIGHT)
    header[800] = DPX_DESCRIPTOR_RGB
    header[801] = 3  # logarithmic
    header[803] = bit_size
    header[804:806] = struct.pack(endian + "H", packing)
    header[806:808] = struct.pack(endian + "H", 0)

    flat = samples.reshape(-1).astype(np.uint32)
    if bit_size == 8:
        payload = flat.astype(np.uint8).tobytes()
    elif bit_size == 16:
        payload = flat.astype(endian + "u2").tobytes()
    elif bit_size == 12:
        words = flat << 4 if packing == 1 else flat
        payload = words.astype(endian + "u2").tobytes()
    elif bit_size == 10:
        triples = flat.reshape(-1, 3)
        if packing == 1:
            words = (triples[:, 0] << 22) | (triples[:, 1] << 12) | (triples[:, 2] << 2)
        else:
            words = (triples[:, 0] << 20) | (triples[:, 1] << 10) | triples[:, 2]
        payload = words.astype(endian + "u4").tobytes()
    else:
        raise ValueError(bit_size)
    path.write_bytes(bytes(header) + payload)


def code_values(maximum: int) -> np.ndarray:
    rng = np.random.default_rng(7)
    return rng.integers(0, maximum + 1, size=(HEIGHT, WIDTH, 3))


def test_8bit(tmp_path):
    values = code_values(255)
    write_dpx(tmp_path / "a.dpx", values, 8, 0)
    image, transfer = read_dpx(str(tmp_path / "a.dpx"))
    assert image.dtype == np.uint8
    assert np.array_equal(image, values)
    assert transfer == "log"


@pytest.mark.parametrize("endian", [">", "<"])
def test_16bit_both_endians(tmp_path, endian):
    values = code_values(65535)
    write_dpx(tmp_path / "a.dpx", values, 16, 0, endian)
    image, _ = read_dpx(str(tmp_path / "a.dpx"))
    assert np.array_equal(image, values)


@pytest.mark.parametrize("packing", [1, 2])
def test_10bit_method_a_and_b(tmp_path, packing):
    values = code_values(1023)
    write_dpx(tmp_path / "a.dpx", values, 10, packing)
    image, _ = read_dpx(str(tmp_path / "a.dpx"))
    assert image.dtype == np.uint16
    assert np.array_equal(image, values * 65535 // 1023)


@pytest.mark.parametrize("packing", [1, 2])
def test_12bit_method_a_and_b(tmp_path, packing):
    values = code_values(4095)
    write_dpx(tmp_path / "a.dpx", values, 12, packing)
    image, _ = read_dpx(str(tmp_path / "a.dpx"))
    assert np.array_equal(image, values * 65535 // 4095)


def test_rejects_non_dpx(tmp_path):
    path = tmp_path / "not.dpx"
    path.write_bytes(b"\0" * 4096)
    with pytest.raises(DPXError):
        read_dpx(str(path))
