#!/bin/bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SKIP_BUILD=0
for arg in "$@"; do
    case "$arg" in
        --skip-build) SKIP_BUILD=1 ;;
        -h|--help)
            echo "Usage: $0 [--skip-build]"
            exit 0
            ;;
        *)
            echo "Unknown option: $arg" >&2
            exit 2
            ;;
    esac
done

APP="$ROOT/dist/Ponte.app"
if [ "$SKIP_BUILD" -eq 0 ] || [ ! -d "$APP" ]; then
    PONTE_SCRATCH="${PONTE_SCRATCH:-$ROOT/.build-rel}" "$ROOT/scripts/bundle.sh"
fi

if [ ! -d "$APP" ]; then
    echo "error: missing $APP" >&2
    exit 1
fi

VERSION="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' "$APP/Contents/Info.plist")"
if [ -z "$VERSION" ]; then
    echo "error: empty CFBundleShortVersionString in $APP/Contents/Info.plist" >&2
    exit 1
fi

DMG="$ROOT/dist/Ponte-${VERSION}-macos-arm64.dmg"
STAGE="$(mktemp -d /private/tmp/ponte-dmg-stage.XXXXXX)"
MNT="$(mktemp -d /private/tmp/ponte-dmg-mnt.XXXXXX)"
TMP_DMG="$(mktemp -u /private/tmp/ponte-dmg.XXXXXX).dmg"

cleanup() {
    hdiutil detach "$MNT" -quiet >/dev/null 2>&1 || true
    rm -rf "$STAGE" "$MNT" "$TMP_DMG"
}
trap cleanup EXIT

ditto --norsrc --noextattr --noacl "$APP" "$STAGE/Ponte.app"
for dylib in "$STAGE/Ponte.app/Contents/Frameworks/"*.dylib; do
    [ -e "$dylib" ] || continue
    codesign --force --sign - "$dylib"
done
codesign --force --options runtime --entitlements "$ROOT/Resources/Ponte.entitlements" --sign - "$STAGE/Ponte.app"
codesign --verify --deep --strict "$STAGE/Ponte.app"

ln -s /Applications "$STAGE/Applications"

cat > "$STAGE/КАК УСТАНОВИТЬ.txt" <<'EOF'
Установка Ponte на Mac (Apple Silicon)

1. Перетащите Ponte.app в папку Applications («Программы»). Не запускайте программу прямо с образа.
2. Первый запуск на новом Mac (сборка без платной нотаризации Apple): если macOS покажет предупреждение, откройте «Системные настройки» → «Конфиденциальность и безопасность» → нажмите «Всё равно открыть» (или выполните в Терминале: xattr -dr com.apple.quarantine /Applications/Ponte.app).
3. Для передачи перевода в звонок установите виртуальный микрофон BlackHole: прямо в окне Ponte (мастер настройки / «Перед звонком» / Настройки) либо командой brew install --cask blackhole-2ch && sudo killall -9 coreaudiod, и выберите BlackHole 2ch микрофоном в Meet / Zoom / Telegram.
EOF

hdiutil create -volname "Ponte ${VERSION}" -srcfolder "$STAGE" -fs HFS+ -format UDZO -imagekey zlib-level=9 -ov "$TMP_DMG"
cp -f "$TMP_DMG" "$DMG"
xattr -c "$DMG" >/dev/null 2>&1 || true

hdiutil verify "$DMG"
if codesign -dv "$DMG" >/dev/null 2>&1; then
    echo "error: DMG must NOT be codesigned (Gatekeeper deviddsk FinderInfo trap)" >&2
    exit 1
fi

XATTRS="$(xattr -l "$DMG" 2>/dev/null || true)"
if printf '%s' "$XATTRS" | grep -qi "deviddsk"; then
    echo "error: unexpected deviddsk xattr on $DMG" >&2
    exit 1
fi

hdiutil attach -readonly -nobrowse -mountpoint "$MNT" "$DMG" >/dev/null
codesign --verify --deep --strict "$MNT/Ponte.app"
CODESIGN_INFO="$(codesign -dvv "$MNT/Ponte.app" 2>&1)"
if ! printf '%s' "$CODESIGN_INFO" | grep -q "Signature=adhoc"; then
    echo "error: expected adhoc signature on mounted Ponte.app" >&2
    printf '%s\n' "$CODESIGN_INFO" >&2
    exit 1
fi
MOUNTED_VER="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' "$MNT/Ponte.app/Contents/Info.plist")"
if [ "$MOUNTED_VER" != "$VERSION" ]; then
    echo "error: version mismatch on mounted Ponte.app: $MOUNTED_VER != $VERSION" >&2
    exit 1
fi
if [ ! -L "$MNT/Applications" ] || [ "$(readlink "$MNT/Applications")" != "/Applications" ]; then
    echo "error: Applications symlink missing or wrong target in DMG" >&2
    exit 1
fi
if [ ! -s "$MNT/КАК УСТАНОВИТЬ.txt" ]; then
    echo "error: КАК УСТАНОВИТЬ.txt missing or empty in DMG" >&2
    exit 1
fi
hdiutil detach "$MNT" >/dev/null

echo "Created and verified Gatekeeper-safe DMG: $DMG"
