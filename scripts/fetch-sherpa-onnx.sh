#!/bin/bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DEST_LIB="$ROOT/Vendor/sherpa-onnx/lib"
C_API_DYLIB="$DEST_LIB/libsherpa-onnx-c-api.dylib"
ORT_DYLIB="$DEST_LIB/libonnxruntime.dylib"

if [ -f "$C_API_DYLIB" ] && [ -f "$ORT_DYLIB" ]; then
    exit 0
fi

URL="https://github.com/k2-fsa/sherpa-onnx/releases/download/v2.0.3/sherpa-onnx-v2.0.3-osx-arm64-shared-lib.tar.bz2"
EXPECTED_BYTES="8997173"
EXPECTED_SHA256="632ea83f617d9995f01a889cc61f19579e64b0964f67e84a3526a94a049d0c70"

STAGE="$(mktemp -d /private/tmp/sherpa-onnx-fetch.XXXXXX)"
cleanup() {
    rm -rf "$STAGE"
}
trap cleanup EXIT

ARCHIVE="$STAGE/sherpa-onnx.tar.bz2"
echo "==> downloading sherpa-onnx v2.0.3 (osx-arm64 shared)"
curl -fL --retry 3 --retry-delay 2 -o "$ARCHIVE" "$URL"

ACTUAL_BYTES="$(stat -f '%z' "$ARCHIVE")"
if [ "$ACTUAL_BYTES" != "$EXPECTED_BYTES" ]; then
    echo "error: sherpa-onnx archive size mismatch: got $ACTUAL_BYTES, expected $EXPECTED_BYTES" >&2
    exit 1
fi

ACTUAL_SHA256="$(shasum -a 256 "$ARCHIVE" | awk '{print $1}')"
if [ "$ACTUAL_SHA256" != "$EXPECTED_SHA256" ]; then
    echo "error: sherpa-onnx archive SHA-256 mismatch: got $ACTUAL_SHA256, expected $EXPECTED_SHA256" >&2
    exit 1
fi

EXTRACT="$STAGE/extract"
mkdir -p "$EXTRACT"
tar -xjf "$ARCHIVE" -C "$EXTRACT"

SRC_C_API="$(find "$EXTRACT" -type f -name 'libsherpa-onnx-c-api.dylib' | head -n 1)"
SRC_ORT="$(find "$EXTRACT" -type f -name 'libonnxruntime*.dylib' ! -type l | head -n 1)"
if [ -z "$SRC_C_API" ] || [ -z "$SRC_ORT" ]; then
    echo "error: expected dylibs not found in sherpa-onnx archive" >&2
    find "$EXTRACT" -maxdepth 4 >&2
    exit 1
fi

OUT_STAGE="$STAGE/out"
mkdir -p "$OUT_STAGE"
cp -f "$SRC_C_API" "$OUT_STAGE/libsherpa-onnx-c-api.dylib"
cp -f "$SRC_ORT" "$OUT_STAGE/libonnxruntime.dylib"
chmod 755 "$OUT_STAGE/libsherpa-onnx-c-api.dylib" "$OUT_STAGE/libonnxruntime.dylib"

# Ensure libsherpa-onnx-c-api.dylib finds @rpath/libonnxruntime*.dylib via @loader_path.
if ! otool -l "$OUT_STAGE/libsherpa-onnx-c-api.dylib" | grep -q '@loader_path'; then
    install_name_tool -add_rpath '@loader_path' "$OUT_STAGE/libsherpa-onnx-c-api.dylib"
fi

# Also check if libsherpa-onnx-c-api links to a versioned libonnxruntime name; if so, match it or remap to @rpath/libonnxruntime.dylib.
ORT_DEP="$(otool -L "$OUT_STAGE/libsherpa-onnx-c-api.dylib" | awk '/libonnxruntime/ {print $1; exit}')"
if [ -n "$ORT_DEP" ] && [ "$ORT_DEP" != "@rpath/libonnxruntime.dylib" ]; then
    install_name_tool -change "$ORT_DEP" "@rpath/libonnxruntime.dylib" "$OUT_STAGE/libsherpa-onnx-c-api.dylib"
fi
install_name_tool -id "@rpath/libonnxruntime.dylib" "$OUT_STAGE/libonnxruntime.dylib"
install_name_tool -id "@rpath/libsherpa-onnx-c-api.dylib" "$OUT_STAGE/libsherpa-onnx-c-api.dylib"
codesign --force --sign - "$OUT_STAGE/libonnxruntime.dylib"
codesign --force --sign - "$OUT_STAGE/libsherpa-onnx-c-api.dylib"
codesign --verify --strict "$OUT_STAGE/libonnxruntime.dylib" "$OUT_STAGE/libsherpa-onnx-c-api.dylib"
xattr -cr "$OUT_STAGE" 2>/dev/null || true

mkdir -p "$DEST_LIB"
cp -X "$OUT_STAGE/libonnxruntime.dylib" "$ORT_DYLIB"
cp -X "$OUT_STAGE/libsherpa-onnx-c-api.dylib" "$C_API_DYLIB"

echo "Installed sherpa-onnx v2.0.3 shared libraries into $DEST_LIB"
