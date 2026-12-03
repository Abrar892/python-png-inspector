"""Zero-dependency PNG parser.

Parses the PNG binary format (RFC 2083 / ISO/IEC 15948): the 8-byte
signature, the chunk stream, IHDR decoding, CRC-32 validation and the
text metadata chunks (tEXt, zTXt, iTXt). The parser never trusts the
input: every structural problem is reported instead of raising, except
a bad signature or a truncated chunk header, which make the file
unparseable at all.
"""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass, field

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

COLOR_TYPES = {
    0: "Grayscale",
    2: "Truecolor",
    3: "Indexed-colour",
    4: "Grayscale with alpha",
    6: "Truecolour with alpha",
}

# Valid (colour type -> bit depths) combinations, PNG spec table 11.1.
VALID_BIT_DEPTHS = {
    0: {1, 2, 4, 8, 16},
    2: {8, 16},
    3: {1, 2, 4, 8},
    4: {8, 16},
    6: {8, 16},
}

INTERLACE_METHODS = {0: "None", 1: "Adam7"}


class PngError(ValueError):
    """Raised when the input is not a PNG at all, or is truncated."""


@dataclass(frozen=True)
class Chunk:
    """One PNG chunk: length, type, data and CRC."""

    type: str
    offset: int
    data: bytes
    crc_stored: int

    @property
    def length(self) -> int:
        return len(self.data)

    @property
    def crc_computed(self) -> int:
        return zlib.crc32(self.type.encode("ascii") + self.data) & 0xFFFFFFFF

    @property
    def crc_ok(self) -> bool:
        return self.crc_computed == self.crc_stored

    @property
    def is_critical(self) -> bool:
        # First letter uppercase => critical chunk (PNG spec 5.4).
        return self.type[0].isupper()

    @property
    def is_ancillary(self) -> bool:
        return not self.is_critical


@dataclass(frozen=True)
class TextChunk:
    """One decoded text metadata entry from tEXt, zTXt or iTXt."""

    keyword: str
    text: str
    source: str  # "tEXt", "zTXt" or "iTXt"
    language: str = ""  # iTXt only
    translated_keyword: str = ""  # iTXt only


@dataclass
class PngImage:
    """The parsed contents of a PNG file, plus any problems found."""

    width: int = 0
    height: int = 0
    bit_depth: int = 0
    color_type: int = 0
    compression_method: int = 0
    filter_method: int = 0
    interlace_method: int = 0
    chunks: list[Chunk] = field(default_factory=list)
    text_chunks: list[TextChunk] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)

    @property
    def color_type_name(self) -> str:
        return COLOR_TYPES.get(self.color_type, f"Unknown ({self.color_type})")

    @property
    def interlace_name(self) -> str:
        return INTERLACE_METHODS.get(
            self.interlace_method, f"Unknown ({self.interlace_method})"
        )

    @property
    def is_apng(self) -> bool:
        return any(c.type == "acTL" for c in self.chunks)

    @property
    def has_ihdr(self) -> bool:
        return any(c.type == "IHDR" for c in self.chunks)

    @property
    def has_iend(self) -> bool:
        return any(c.type == "IEND" for c in self.chunks)

    @property
    def chunk_types(self) -> list[str]:
        return [c.type for c in self.chunks]


def _decode_text(data: bytes, source: str, problems: list[str]) -> TextChunk | None:
    """Decode one tEXt / zTXt / iTXt chunk body into a TextChunk."""
    try:
        if source == "tEXt":
            keyword, _, raw = data.partition(b"\x00")
            return TextChunk(
                keyword=keyword.decode("latin-1"),
                text=raw.decode("latin-1"),
                source=source,
            )
        if source == "zTXt":
            keyword, _, rest = data.partition(b"\x00")
            if not rest:
                problems.append("zTXt chunk has no compression method byte")
                return None
            method = rest[0]
            if method != 0:
                problems.append(f"zTXt chunk uses unknown compression method {method}")
                return None
            try:
                text = zlib.decompress(rest[1:]).decode("latin-1")
            except zlib.error as exc:
                problems.append(f"zTXt chunk has corrupt compressed text: {exc}")
                return None
            return TextChunk(
                keyword=keyword.decode("latin-1"), text=text, source=source
            )
        # iTXt: keyword NUL compression-flag compression-method
        #        language-tag NUL translated-keyword NUL text (UTF-8).
        keyword, _, rest = data.partition(b"\x00")
        if len(rest) < 2:
            problems.append("iTXt chunk is too short for its header")
            return None
        compressed, method = rest[0], rest[1]
        if method != 0:
            problems.append(f"iTXt chunk uses unknown compression method {method}")
            return None
        rest = rest[2:]
        language, _, rest = rest.partition(b"\x00")
        translated, _, raw = rest.partition(b"\x00")
        try:
            text = zlib.decompress(raw).decode("utf-8") if compressed else raw.decode("utf-8")
        except (zlib.error, UnicodeDecodeError) as exc:
            problems.append(f"iTXt chunk has undecodable text: {exc}")
            return None
        return TextChunk(
            keyword=keyword.decode("utf-8", "replace"),
            text=text,
            source=source,
            language=language.decode("ascii", "replace"),
            translated_keyword=translated.decode("utf-8", "replace"),
        )
    except UnicodeDecodeError as exc:  # pragma: no cover - defensive
        problems.append(f"{source} chunk has undecodable text: {exc}")
        return None


def _parse_ihdr(chunk: Chunk, image: PngImage) -> None:
    if len(chunk.data) != 13:
        image.problems.append(
            f"IHDR chunk is {len(chunk.data)} bytes, expected 13"
        )
        return
    (image.width, image.height, image.bit_depth, image.color_type,
     image.compression_method, image.filter_method,
     image.interlace_method) = struct.unpack(">IIBBBBB", chunk.data)
    if image.color_type not in COLOR_TYPES:
        image.problems.append(f"Unknown colour type {image.color_type}")
    elif image.bit_depth not in VALID_BIT_DEPTHS[image.color_type]:
        image.problems.append(
            f"Bit depth {image.bit_depth} is invalid for colour type "
            f"{image.color_type} ({image.color_type_name})"
        )
    if image.compression_method != 0:
        image.problems.append(
            f"Unknown compression method {image.compression_method}"
        )
    if image.filter_method != 0:
        image.problems.append(f"Unknown filter method {image.filter_method}")
    if image.interlace_method not in INTERLACE_METHODS:
        image.problems.append(
            f"Unknown interlace method {image.interlace_method}"
        )


def parse(data: bytes) -> PngImage:
    """Parse PNG bytes into a PngImage, collecting structural problems.

    Raises PngError only when the data cannot be a PNG at all (wrong
    signature, or a chunk header that runs past the end of the data).
    Every other defect is reported in ``image.problems`` so callers can
    still inspect what survived.
    """
    if len(data) < 8 or data[:8] != PNG_SIGNATURE:
        raise PngError("not a PNG file: bad 8-byte signature")
    image = PngImage()
    pos = 8
    seen_ihdr = False
    seen_iend = False
    while pos < len(data):
        if seen_iend:
            image.problems.append(
                f"{len(data) - pos} trailing byte(s) after IEND"
            )
            break
        if pos + 8 > len(data):
            raise PngError(
                f"truncated chunk header at offset {pos}: "
                f"{len(data) - pos} byte(s) left"
            )
        (length,) = struct.unpack(">I", data[pos:pos + 4])
        raw_type = data[pos + 4:pos + 8]
        try:
            ctype = raw_type.decode("ascii")
        except UnicodeDecodeError:
            raise PngError(f"chunk type at offset {pos} is not ASCII")
        if not ctype.isalpha():
            raise PngError(
                f"invalid chunk type {raw_type!r} at offset {pos}"
            )
        body_start = pos + 8
        body_end = body_start + length
        if body_end + 4 > len(data):
            raise PngError(
                f"truncated {ctype} chunk at offset {pos}: declares "
                f"{length} data bytes but only {len(data) - body_start} remain"
            )
        (crc_stored,) = struct.unpack(">I", data[body_end:body_end + 4])
        chunk = Chunk(
            type=ctype,
            offset=pos,
            data=data[body_start:body_end],
            crc_stored=crc_stored,
        )
        image.chunks.append(chunk)
        if not chunk.crc_ok:
            image.problems.append(
                f"{ctype} chunk at offset {pos} has a CRC mismatch "
                f"(stored {crc_stored:08x}, computed {chunk.crc_computed:08x})"
            )
        if ctype == "IHDR":
            if seen_ihdr:
                image.problems.append("duplicate IHDR chunk")
            elif image.chunks[0] is not chunk:
                image.problems.append("IHDR is not the first chunk")
            seen_ihdr = True
            _parse_ihdr(chunk, image)
        elif ctype == "IEND":
            seen_iend = True
            if chunk.data:
                image.problems.append("IEND chunk carries data")
        elif ctype in ("tEXt", "zTXt", "iTXt"):
            text = _decode_text(chunk.data, ctype, image.problems)
            if text is not None:
                image.text_chunks.append(text)
        elif chunk.is_critical and ctype not in ("IHDR", "PLTE", "IDAT", "IEND"):
            image.problems.append(f"unknown critical chunk {ctype}")
        pos = body_end + 4
    if not seen_ihdr:
        image.problems.append("missing IHDR chunk")
    if not seen_iend:
        image.problems.append("missing IEND chunk")
    return image


def parse_file(path: str) -> PngImage:
    """Parse the PNG at *path* (``-`` reads stdin)."""
    if path == "-":
        import sys

        return parse(sys.stdin.buffer.read())
    with open(path, "rb") as fh:
        return parse(fh.read())


def summarize(image: PngImage) -> dict:
    """A JSON-friendly summary of the parsed image."""
    return {
        "width": image.width,
        "height": image.height,
        "bit_depth": image.bit_depth,
        "color_type": image.color_type,
        "color_type_name": image.color_type_name,
        "compression_method": image.compression_method,
        "filter_method": image.filter_method,
        "interlace_method": image.interlace_method,
        "interlace_name": image.interlace_name,
        "is_apng": image.is_apng,
        "chunk_count": len(image.chunks),
        "chunk_types": image.chunk_types,
        "text_chunks": [
            {
                "keyword": t.keyword,
                "text": t.text,
                "source": t.source,
                "language": t.language,
                "translated_keyword": t.translated_keyword,
            }
            for t in image.text_chunks
        ],
        "problems": image.problems,
    }
