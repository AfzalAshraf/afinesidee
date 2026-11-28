#!/usr/bin/env python3
"""Publish the install site to the folder GitHub Pages can serve.

GitHub Pages may only publish from a branch root or ``/docs``, so the canonical
page lives in ``website/index.html`` and this copies it to ``docs/index.html``.
``tests/test_website.py`` asserts the two stay identical, so the published copy
cannot silently drift from the source.

Usage: python3 tools/build_website.py [--check]
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "website" / "index.html"
TARGET = ROOT / "docs" / "index.html"
NOJEKYLL = ROOT / "docs" / ".nojekyll"


def main(argv: list[str]) -> int:
    if not SOURCE.is_file():
        print(f"missing source: {SOURCE}", file=sys.stderr)
        return 1
    expected = SOURCE.read_bytes()
    if "--check" in argv:
        actual = TARGET.read_bytes() if TARGET.is_file() else b""
        if actual != expected:
            print("docs/index.html is out of date: run python3 tools/build.py",
                  file=sys.stderr)
            return 1
        print("install site is up to date")
        return 0
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    TARGET.write_bytes(expected)
    # Serve markdown and files verbatim instead of running them through Jekyll.
    NOJEKYLL.touch(exist_ok=True)
    print(f"published {TARGET.relative_to(ROOT)} ({len(expected)} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
