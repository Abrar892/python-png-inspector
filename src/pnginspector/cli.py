"""Command-line interface for pnginspector.

Commands:
    inspect  show dimensions, colour info and a problem summary
    chunks   list every chunk with offset, length and CRC status
    text     print embedded tEXt / zTXt / iTXt metadata
    check    validate structure and CRCs; exit 2 when anything is wrong

Every command accepts a file path, or ``-`` for stdin, and ``--json``
for machine-readable output. ``check`` is meant for CI: it exits 0
only when the file parses cleanly with no problems at all.
"""

from __future__ import annotations

import argparse
import json
import sys

from .png import PngError, parse_file, summarize

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_CHECK_FAILED = 2


def _emit(payload, as_json: bool) -> None:
    if as_json:
        print(json.dumps(payload, indent=2))
    else:
        print(payload)


def _load(path: str):
    try:
        return parse_file(path)
    except PngError as exc:
        print(f"pnginspector: {exc}", file=sys.stderr)
        return None
    except OSError as exc:
        print(f"pnginspector: cannot read {path}: {exc}", file=sys.stderr)
        return None


def _cmd_inspect(args: argparse.Namespace) -> int:
    image = _load(args.path)
    if image is None:
        return EXIT_ERROR
    if args.json:
        _emit(summarize(image), as_json=True)
        return EXIT_OK
    lines = [
        f"{args.path}: {image.width}x{image.height}, "
        f"{image.bit_depth}-bit {image.color_type_name}",
        f"Interlace: {image.interlace_name}",
        f"Chunks: {len(image.chunks)} "
        f"({', '.join(image.chunk_types)})",
    ]
    if image.is_apng:
        lines.append("Animated PNG (APNG)")
    if image.text_chunks:
        lines.append(f"Text entries: {len(image.text_chunks)}")
    if image.problems:
        lines.append(f"Problems ({len(image.problems)}):")
        lines.extend(f"  - {p}" for p in image.problems)
    print("\n".join(lines))
    return EXIT_OK


def _cmd_chunks(args: argparse.Namespace) -> int:
    image = _load(args.path)
    if image is None:
        return EXIT_ERROR
    if args.json:
        _emit(
            [
                {
                    "type": c.type,
                    "offset": c.offset,
                    "length": c.length,
                    "crc_ok": c.crc_ok,
                    "critical": c.is_critical,
                }
                for c in image.chunks
            ],
            as_json=True,
        )
        return EXIT_OK
    print(f"{'TYPE':6} {'OFFSET':>8} {'LENGTH':>8}  CRC")
    for c in image.chunks:
        print(
            f"{c.type:6} {c.offset:8} {c.length:8}  "
            f"{'ok' if c.crc_ok else 'MISMATCH'}"
        )
    return EXIT_OK


def _cmd_text(args: argparse.Namespace) -> int:
    image = _load(args.path)
    if image is None:
        return EXIT_ERROR
    if args.json:
        _emit(
            [
                {
                    "keyword": t.keyword,
                    "text": t.text,
                    "source": t.source,
                    "language": t.language,
                    "translated_keyword": t.translated_keyword,
                }
                for t in image.text_chunks
            ],
            as_json=True,
        )
        return EXIT_OK
    if not image.text_chunks:
        print("No text metadata.")
        return EXIT_OK
    for t in image.text_chunks:
        print(f"{t.keyword} [{t.source}]: {t.text}")
    return EXIT_OK


def _cmd_check(args: argparse.Namespace) -> int:
    """Validate each path; exit 2 if any file has problems."""
    failed = False
    results = []
    for path in args.paths:
        image = _load(path)
        if image is None:
            failed = True
            results.append({"path": path, "ok": False, "problems": ["unreadable"]})
            continue
        if image.problems:
            failed = True
        results.append(
            {"path": path, "ok": not image.problems, "problems": image.problems}
        )
    if args.json:
        _emit(results, as_json=True)
    else:
        for r in results:
            if r["ok"]:
                print(f"{r['path']}: OK")
            else:
                print(f"{r['path']}: FAIL")
                for p in r["problems"]:
                    print(f"  - {p}")
    return EXIT_CHECK_FAILED if failed else EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pnginspector",
        description="Inspect and validate PNG files: chunks, CRCs and metadata.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_inspect = sub.add_parser("inspect", help="show dimensions and summary")
    p_inspect.add_argument("path", help="PNG file, or - for stdin")
    p_inspect.add_argument("--json", action="store_true")
    p_inspect.set_defaults(func=_cmd_inspect)

    p_chunks = sub.add_parser("chunks", help="list every chunk")
    p_chunks.add_argument("path", help="PNG file, or - for stdin")
    p_chunks.add_argument("--json", action="store_true")
    p_chunks.set_defaults(func=_cmd_chunks)

    p_text = sub.add_parser("text", help="print embedded text metadata")
    p_text.add_argument("path", help="PNG file, or - for stdin")
    p_text.add_argument("--json", action="store_true")
    p_text.set_defaults(func=_cmd_text)

    p_check = sub.add_parser(
        "check", help="validate files; exit 2 when a file has problems"
    )
    p_check.add_argument("paths", nargs="+", help="PNG files to validate")
    p_check.add_argument("--json", action="store_true")
    p_check.set_defaults(func=_cmd_check)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
