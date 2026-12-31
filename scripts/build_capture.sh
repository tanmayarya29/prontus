#!/bin/sh
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
SRC="$ROOT/native/prontus-capture.swift"
OUT_DIR="${PRONTUS_BIN_DIR:-$HOME/.prontus/bin}"
OUT="$OUT_DIR/prontus-capture"

if [ "$(uname -s)" != "Darwin" ]; then
    echo "prontus-capture is macOS-only." >&2
    exit 1
fi

if ! command -v swiftc >/dev/null 2>&1; then
    echo "swiftc not found. Install Xcode Command Line Tools first." >&2
    exit 1
fi

mkdir -p "$OUT_DIR"
swiftc -O \
    -framework ScreenCaptureKit \
    -framework CoreGraphics \
    -framework ImageIO \
    -framework UniformTypeIdentifiers \
    -framework AppKit \
    "$SRC" -o "$OUT"
chmod 755 "$OUT"
echo "Built $OUT"
