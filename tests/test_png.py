"""Tests for the PNG parser (pnginspector.png).

Fixtures are built in-memory: a tiny helper assembles valid chunks with
correct CRCs, so every malformed variant is constructed deliberately
rather than copied from a real file.
"""

import struct
import zlib

import pytest

from pnginspector.png import PNG_SIGNATURE, PngError, parse


def chunk(ctype: str, data: bytes = b"", crc: int | None = None) -> bytes:
    if crc is None:
        crc = zlib.crc32(ctype.encode("ascii") + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + ctype.encode("ascii") + data + struct.pack(">I", crc)


def ihdr(width=2, height=3, bit_depth=8, color_type=6, interlace=0) -> bytes:
    return chunk(
        "IHDR",
        struct.pack(">IIBBBBB", width, height, bit_depth, color_type, 0, 0, interlace),
    )


def minimal_png(**ihdr_kwargs) -> bytes:
    return (
        PNG_SIGNATURE
        + ihdr(**ihdr_kwargs)
        + chunk("IDAT", zlib.compress(b"\x00\x00\x00\x00\x00\x00\x00\x00"))
        + chunk("IEND")
    )


def test_parses_minimal_png():
    img = parse(minimal_png())
    assert img.width == 2
    assert img.height == 3
    assert img.bit_depth == 8
    assert img.color_type == 6
    assert img.color_type_name == "Truecolour with alpha"
    assert img.interlace_name == "None"
    assert img.chunk_types == ["IHDR", "IDAT", "IEND"]
    assert img.problems == []
    assert not img.is_apng


def test_color_type_names():
    for code, name in {
        0: "Grayscale",
        2: "Truecolor",
        3: "Indexed-colour",
        4: "Grayscale with alpha",
    }.items():
        img = parse(minimal_png(color_type=code, bit_depth=8 if code != 3 else 4))
        assert img.color_type_name == name
        assert img.problems == []


def test_interlace_adam7_reported():
    img = parse(minimal_png(interlace=1))
    assert img.interlace_name == "Adam7"
    assert img.problems == []


def test_apng_detected():
    data = PNG_SIGNATURE + ihdr() + chunk("acTL", struct.pack(">II", 2, 0)) + chunk("IEND")
    assert parse(data).is_apng


def test_bad_signature_rejected():
    with pytest.raises(PngError, match="signature"):
        parse(b"not a png at all")


def test_short_input_rejected():
    with pytest.raises(PngError, match="signature"):
        parse(b"\x89PNG")


def test_empty_input_rejected():
    with pytest.raises(PngError, match="signature"):
        parse(b"")


def test_crc_mismatch_reported_not_raised():
    bad = PNG_SIGNATURE + ihdr() + chunk("IDAT", b"junk", crc=0xDEADBEEF) + chunk("IEND")
    img = parse(bad)
    assert len(img.problems) == 1
    assert "IDAT" in img.problems[0] and "CRC mismatch" in img.problems[0]
    assert img.chunks[1].crc_ok is False
    assert img.chunks[0].crc_ok is True


def test_truncated_chunk_data_raises():
    data = PNG_SIGNATURE + ihdr() + struct.pack(">I", 100) + b"IDAT" + b"short"
    with pytest.raises(PngError, match="truncated IDAT"):
        parse(data)


def test_truncated_chunk_header_raises():
    with pytest.raises(PngError, match="truncated chunk header"):
        parse(PNG_SIGNATURE + ihdr() + b"\x00\x00")


def test_non_ascii_chunk_type_raises():
    data = PNG_SIGNATURE + ihdr() + struct.pack(">I", 0) + b"\xff\xfe\x00\x01" + struct.pack(">I", 0)
    with pytest.raises(PngError):
        parse(data)


def test_missing_iend_reported():
    img = parse(PNG_SIGNATURE + ihdr() + chunk("IDAT", b"x"))
    assert "missing IEND chunk" in img.problems


def test_missing_ihdr_reported():
    img = parse(PNG_SIGNATURE + chunk("IDAT", b"x") + chunk("IEND"))
    assert "missing IHDR chunk" in img.problems


def test_trailing_bytes_after_iend_reported():
    img = parse(minimal_png() + b"junkjunk")
    assert any("trailing byte" in p for p in img.problems)


def test_duplicate_ihdr_reported():
    img = parse(PNG_SIGNATURE + ihdr() + ihdr() + chunk("IEND"))
    assert "duplicate IHDR chunk" in img.problems


def test_ihdr_not_first_reported():
    img = parse(PNG_SIGNATURE + chunk("gAMA", struct.pack(">I", 45455)) + ihdr() + chunk("IEND"))
    assert "IHDR is not the first chunk" in img.problems


def test_ihdr_wrong_length_reported():
    img = parse(PNG_SIGNATURE + chunk("IHDR", b"\x00" * 5) + chunk("IEND"))
    assert any("IHDR chunk is 5 bytes" in p for p in img.problems)


def test_invalid_bit_depth_for_color_type():
    img = parse(minimal_png(color_type=2, bit_depth=4))
    assert any("Bit depth 4 is invalid" in p for p in img.problems)


def test_unknown_color_type():
    img = parse(minimal_png(color_type=5, bit_depth=8))
    assert any("Unknown colour type 5" in p for p in img.problems)


def test_unknown_interlace_method():
    img = parse(minimal_png(interlace=9))
    assert any("Unknown interlace method 9" in p for p in img.problems)


def test_unknown_critical_chunk_reported():
    img = parse(PNG_SIGNATURE + ihdr() + chunk("ABCD", b"") + chunk("IEND"))
    assert "unknown critical chunk ABCD" in img.problems


def test_unknown_ancillary_chunk_allowed():
    img = parse(PNG_SIGNATURE + ihdr() + chunk("abcd", b"") + chunk("IEND"))
    assert img.problems == []


def test_iend_with_data_reported():
    img = parse(PNG_SIGNATURE + ihdr() + chunk("IEND", b"extra"))
    assert "IEND chunk carries data" in img.problems


def test_text_chunk_decoded():
    data = (
        PNG_SIGNATURE
        + ihdr()
        + chunk("tEXt", b"Author\x00Ada Lovelace")
        + chunk("IEND")
    )
    img = parse(data)
    assert len(img.text_chunks) == 1
    assert img.text_chunks[0].keyword == "Author"
    assert img.text_chunks[0].text == "Ada Lovelace"
    assert img.text_chunks[0].source == "tEXt"
    assert img.problems == []


def test_ztxt_chunk_decompressed():
    data = (
        PNG_SIGNATURE
        + ihdr()
        + chunk("zTXt", b"Comment\x00\x00" + zlib.compress(b"hello world"))
        + chunk("IEND")
    )
    img = parse(data)
    assert img.text_chunks[0].text == "hello world"
    assert img.text_chunks[0].source == "zTXt"


def test_ztxt_bad_compression_reported():
    data = PNG_SIGNATURE + ihdr() + chunk("zTXt", b"Comment\x00\x00not-zlib") + chunk("IEND")
    img = parse(data)
    assert img.text_chunks == []
    assert any("corrupt compressed text" in p for p in img.problems)


def test_itxt_chunk_decoded():
    body = b"Title\x00\x00\x00\x00\x00Hello \xe2\x9c\x93"
    data = PNG_SIGNATURE + ihdr() + chunk("iTXt", body) + chunk("IEND")
    img = parse(data)
    assert img.text_chunks[0].keyword == "Title"
    assert img.text_chunks[0].text == "Hello ✓"
    assert img.text_chunks[0].source == "iTXt"


def test_itxt_compressed_decoded():
    body = b"Note\x00\x01\x00\x00\x00" + zlib.compress("compressed ✓".encode())
    data = PNG_SIGNATURE + ihdr() + chunk("iTXt", body) + chunk("IEND")
    img = parse(data)
    assert img.text_chunks[0].text == "compressed ✓"


def test_itxt_with_language_and_translation():
    body = "Desc\x00\x00\x00en-GB\x00Description\x00A picture".encode()
    data = PNG_SIGNATURE + ihdr() + chunk("iTXt", body) + chunk("IEND")
    img = parse(data)
    t = img.text_chunks[0]
    assert t.language == "en-GB"
    assert t.translated_keyword == "Description"
    assert t.text == "A picture"


def test_chunk_properties():
    img = parse(minimal_png())
    ihdr_chunk = img.chunks[0]
    assert ihdr_chunk.is_critical is True
    assert ihdr_chunk.is_ancillary is False
    assert ihdr_chunk.length == 13


def test_summarize_shape():
    from pnginspector.png import summarize

    summary = summarize(parse(minimal_png()))
    assert summary["width"] == 2
    assert summary["height"] == 3
    assert summary["color_type_name"] == "Truecolour with alpha"
    assert summary["is_apng"] is False
    assert summary["chunk_types"] == ["IHDR", "IDAT", "IEND"]
    assert summary["problems"] == []
