#!/bin/sh
# Assemble the examples with Zig and run every host-side check.
#
# Usage: scripts/check.sh
# Zig and Python are taken from $ZIG and $PYTHON (defaults: zig, python3).
# Set PYTHON=python on hosts where that is the only interpreter name.
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
ZIG=${ZIG:-zig}
PYTHON=${PYTHON:-python3}

command -v "$ZIG" >/dev/null 2>&1 || {
    echo "Zig not found: $ZIG (set ZIG or install Zig 0.15.x)" >&2
    exit 1
}
command -v "$PYTHON" >/dev/null 2>&1 || {
    echo "Python not found: $PYTHON (set PYTHON)" >&2
    exit 1
}

mkdir -p "$ROOT/build"

build() {
    arch=$1
    source=$2
    triple=$3
    output=$4
    echo "Assembling $source for $triple"
    "$ZIG" cc -x assembler -nostdlib -static -target "$triple" \
        "$ROOT/$source" -o "$ROOT/build/$output"
    "$PYTHON" "$ROOT/scripts/check_elf.py" --arch "$arch" "$ROOT/build/$output"
}

build x86_64 main.asm x86_64-linux-musl echo-x86_64
build arm ARM.asm arm-linux-musleabi echo-armv7
build aarch64 aarch64.asm aarch64-linux-musl echo-aarch64

"$PYTHON" "$ROOT/scripts/check_sources.py"

cd "$ROOT"
"$PYTHON" -m unittest discover -s tests -p 'test_*.py'

echo "All checks passed."
