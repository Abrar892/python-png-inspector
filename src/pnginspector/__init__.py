"""pnginspector — inspect and validate PNG files from the command line."""

from .png import PngError, PngImage, TextChunk, Chunk, parse, parse_file, summarize

__all__ = [
    "PngError",
    "PngImage",
    "TextChunk",
    "Chunk",
    "parse",
    "parse_file",
    "summarize",
]

__version__ = "1.0.0"
