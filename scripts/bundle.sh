#!/usr/bin/env bash
# Builds dist/Ponte.app (release) and signs it.
# Signing uses the first "Apple Development" identity in the keychain, so TCC grants
# (microphone, audio capture, speech) survive rebuilds; ad-hoc ("-") otherwise.
#   PONTE_SCRATCH=<dir>   SwiftPM scratch path (default: .build)
#   PONTE_SIGN=<identity> force a signing identity (hash or name)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SCRATCH="${PONTE_SCRATCH:-$ROOT/.build}"
APP="$ROOT/dist/Ponte.app"

echo "==> swift build -c release"
swift build -c release --package-path "$ROOT" --scratch-path "$SCRATCH" --product Ponte
BIN_DIR="$(swift build -c release --package-path "$ROOT" --scratch-path "$SCRATCH" --show-bin-path)"

echo "==> fetching sherpa-onnx shared libraries"
"$ROOT/scripts/fetch-sherpa-onnx.sh"

echo "==> assembling $APP"
STAGE="$(mktemp -d /private/tmp/ponte-bundle.XXXXXX)"
trap 'rm -rf "$STAGE"' EXIT
STAGE_APP="$STAGE/Ponte.app"

mkdir -p "$STAGE_APP/Contents/MacOS" "$STAGE_APP/Contents/Resources" "$STAGE_APP/Contents/Frameworks"
cp -X "$BIN_DIR/Ponte" "$STAGE_APP/Contents/MacOS/Ponte"
cp -X "$ROOT/Vendor/sherpa-onnx/lib/libonnxruntime.dylib" "$STAGE_APP/Contents/Frameworks/libonnxruntime.dylib"
cp -X "$ROOT/Vendor/sherpa-onnx/lib/libsherpa-onnx-c-api.dylib" "$STAGE_APP/Contents/Frameworks/libsherpa-onnx-c-api.dylib"
cp -X "$ROOT/Resources/Info.plist" "$STAGE_APP/Contents/Info.plist"
printf 'APPL????' > "$STAGE_APP/Contents/PkgInfo"
if [[ -f "$ROOT/Resources/AppIcon.icns" ]]; then
    cp -X "$ROOT/Resources/AppIcon.icns" "$STAGE_APP/Contents/Resources/AppIcon.icns"
fi
# The Ponte Camera extension (camera/extension, with cm.wasm built from the camera spec by camera/build-wasm.sh):
# Ponte copies it to ~/Library/Application Support/Ponte/PonteCamera, which BrowserOS loads unpacked.
ditto --norsrc --noextattr --noacl "$ROOT/camera/extension" "$STAGE_APP/Contents/Resources/PonteCamera"
# SwiftPM resource bundles, if any target ever declares resources.
shopt -s nullglob
for bundle in "$BIN_DIR"/*.bundle "$BIN_DIR"/*.resources; do
    ditto --norsrc --noextattr --noacl "$bundle" "$STAGE_APP/Contents/Resources/$(basename "$bundle")"
done
shopt -u nullglob
xattr -cr "$STAGE_APP" 2>/dev/null || true
plutil -lint "$STAGE_APP/Contents/Info.plist" >/dev/null

IDENTITY="${PONTE_SIGN:-}"
if [[ -z "$IDENTITY" ]]; then
    IDENTITY="$(security find-identity -v -p codesigning 2>/dev/null \
        | awk '/"Apple Development/ { print $2; exit }')"
fi
ENTITLEMENTS="$ROOT/Resources/Ponte.entitlements"
if [[ -n "$IDENTITY" ]]; then
    for dylib in "$STAGE_APP/Contents/Frameworks/"*.dylib; do
        [[ -e "$dylib" ]] || continue
        codesign --force --timestamp=none --sign "$IDENTITY" "$dylib"
    done
    echo "==> codesign with Apple Development identity $IDENTITY"
    codesign --force --options runtime --timestamp=none \
        --entitlements "$ENTITLEMENTS" --sign "$IDENTITY" "$STAGE_APP"
else
    for dylib in "$STAGE_APP/Contents/Frameworks/"*.dylib; do
        [[ -e "$dylib" ]] || continue
        codesign --force --sign - "$dylib"
    done
    echo "==> no Apple Development identity: ad-hoc signature (TCC may ask again after each rebuild)"
    codesign --force --options runtime --entitlements "$ENTITLEMENTS" --sign - "$STAGE_APP"
fi
codesign --verify --deep --strict "$STAGE_APP"

mkdir -p "$(dirname "$APP")"
rm -rf "$APP"
cp -R "$STAGE_APP" "$APP"

echo "$APP"
