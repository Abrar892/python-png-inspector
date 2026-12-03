# pnginspector

A zero-dependency PNG inspector CLI. It parses the PNG binary format
directly — signature, chunk stream, CRC-32 validation, IHDR decoding
and the `tEXt` / `zTXt` / `iTXt` metadata chunks — and reports what it
finds instead of silently trusting the file.

## Why

Most tools either render a PNG or reject it. `pnginspector` answers the
questions in between: *is this file structurally sound, what chunks
does it carry, and what metadata is embedded in it?* The `check`
command is built for CI pipelines, where a corrupt or truncated asset
should fail the build rather than ship.

## Install

Requires Python 3.10+ and nothing else — the parser uses only the
standard library.

```bash
pip install .
pnginspector inspect photo.png
```

Or run it without installing:

```bash
PYTHONPATH=src python -m pnginspector.cli inspect photo.png
```

## Usage

```bash
# Dimensions, colour info, chunk list and any problems found
pnginspector inspect photo.png

# Every chunk with offset, length and CRC status
pnginspector chunks photo.png

# Embedded text metadata (Author, Description, ...)
pnginspector text photo.png

# Validate one or more files; exit 0 only when everything is clean
pnginspector check a.png b.png
```

Every command accepts `-` to read from stdin, and `--json` for
machine-readable output:

```bash
cat photo.png | pnginspector inspect - --json
pnginspector check --json assets/*.png
```

Exit codes: `0` success, `1` unreadable input or bad signature,
`2` `check` found a problem.

## What it checks

- 8-byte PNG signature
- Per-chunk CRC-32 (stored vs computed)
- Truncated chunk headers and bodies
- IHDR present, first, and exactly 13 bytes; valid bit-depth /
  colour-type combinations; known compression, filter and interlace
  methods
- Missing IEND, trailing bytes after IEND, duplicate IHDR
- Unknown critical chunks (ancillary ones are fine)
- `zTXt` / `iTXt` decompression and UTF-8 decoding

A file with problems still parses — `inspect` shows whatever
survived — so you can see *how* a PNG is broken, not just that it is.

## Design decisions

1. **No dependencies, not even Pillow.** The PNG format is small
   enough to parse by hand, and hand-rolling it is the point: the
   parser is ~250 lines and fully testable.
2. **Problems are data, not exceptions.** Only a bad signature or a
   truncated chunk header raises `PngError`; every other defect lands
   in `image.problems`, so a half-corrupt file can still be inspected.
3. **CRC over type + data, exactly as the spec says.** The CRC covers
   the chunk type bytes plus the data — a common mistake is to hash
   the data alone.
4. **CLI is a thin shell over a library.** `pnginspector.png` exposes
   `parse()`, `parse_file()` and `summarize()` for embedding in other
   tools; the CLI only formats and exits.

## Examples

```bash
$ pnginspector inspect logo.png
logo.png: 512x512, 8-bit Truecolour with alpha
Interlace: None
Chunks: 6 (IHDR, gAMA, tEXt, PLTE, IDAT, IEND)
Text entries: 1

$ pnginspector chunks logo.png
TYPE     OFFSET   LENGTH  CRC
IHDR          8       13  ok
gAMA         33        4  ok
tEXt         49       18  ok
PLTE         79      768  ok
IDAT        859    18204  ok
IEND      19075        0  ok

$ pnginspector check --json dist/*.png | python -m json.tool
```

## Tests

```bash
python -m pytest
```

48 tests: hand-built valid and deliberately corrupted PNG fixtures
cover the parser, all three text chunk types, every validation rule
and the CLI's exit codes.
