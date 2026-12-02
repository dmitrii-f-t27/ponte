#!/bin/bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
"$ROOT/scripts/build_app.sh"

APP="$ROOT/dist/Ponte.app"
VERSION="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' "$APP/Contents/Info.plist")"
DMG="$ROOT/dist/Ponte-${VERSION}-macos-arm64.dmg"
ZIP="$ROOT/dist/Ponte-${VERSION}-macos-arm64.zip"
SUMS="$ROOT/dist/Ponte-${VERSION}-SHA256SUMS.txt"

STAGE="$(mktemp -d /private/tmp/ponte-dmg-stage.XXXXXX)"
MNT="$(mktemp -d /private/tmp/ponte-dmg-mnt.XXXXXX)"
TMP_DMG="$(mktemp -u /private/tmp/ponte-dmg.XXXXXX).dmg"

cleanup() {
    hdiutil detach "$MNT" -quiet >/dev/null 2>&1 || true
    rm -rf "$STAGE" "$MNT" "$TMP_DMG"
}
trap cleanup EXIT

ditto --norsrc --noextattr --noacl "$APP" "$STAGE/Ponte.app"
for helper in AudioProbe ScreenOCR BlackHoleStreamer; do
    if [ -f "$STAGE/Ponte.app/Contents/MacOS/$helper" ]; then
        codesign --force --options runtime --entitlements "$ROOT/macos/BRCaller.entitlements" --sign - "$STAGE/Ponte.app/Contents/MacOS/$helper"
    fi
done
codesign --force --options runtime --entitlements "$ROOT/macos/BRCaller.entitlements" --sign - "$STAGE/Ponte.app"
codesign --verify --deep --strict "$STAGE/Ponte.app"

rm -f "$ZIP"
ditto -c -k --sequesterRsrc --keepParent "$STAGE/Ponte.app" "$ZIP"
xattr -c "$ZIP" >/dev/null 2>&1 || true

ln -s /Applications "$STAGE/Applications"

cat > "$STAGE/КАК УСТАНОВИТЬ.txt" <<EOF
Ponte v${VERSION} (T · Translator) — Синхронный переводчик звонков и Ко-Пилот собеседований (Liquid Glass)
Разработчик: Ternara Studio (© 2026 Ternara Studio. All rights reserved.)
Идентификатор пакета: app.ponte.translator

Установка на Mac (Apple Silicon):

1. Перетащите «Ponte.app» в папку Applications («Программы») или на Рабочий стол. Не запускайте программу прямо с примонтированного образа.
2. Первый запуск на новом Mac: если macOS покажет предупреждение, откройте «Системные настройки» → «Конфиденциальность и безопасность» → нажмите «Всё равно открыть» (или выполните в Терминале: xattr -dr com.apple.quarantine /Applications/Ponte.app).
3. При первом запуске автоматически откроется Мастер настройки и проверки каналов звука (⌘0): вы выдадите разрешения на микрофон и звук браузеров, увидите наглядную схему настройки Google Meet / Zoom и проверите наушники, микрофон и BlackHole 2ch в 1 клик.
4. Ponte работает как полупрозрачный плавающий HUD-триптих прямо под веб-камерой MacBook (чтобы ваш взгляд всегда смотрел в камеру):
   • ⌘0 — Мастер настройки и проверка всех каналов звука
   • ⌘1 — Мини-плеер у камеры (режим Hermes)
   • ⌘2 — Триптих у камеры (Собеседник · Суфлёр/Ко-пилот · Ваш ответ)
   • ⌘3 — Полное окно (Лайв-кодинг и разбор тестовых заданий)
   • ⌘P — Закрепить поверх всех окон (Always-on-Top)
5. Для передачи переведённой речи в Google Meet / Zoom выберите «BlackHole 2ch» микрофоном в настройках звонка (brew install --cask blackhole-2ch), а системный выход macOS оставьте на наушниках или динамиках.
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
    echo "error: Applications symlink missing in DMG" >&2
    exit 1
fi
if [ ! -s "$MNT/КАК УСТАНОВИТЬ.txt" ]; then
    echo "error: КАК УСТАНОВИТЬ.txt missing or empty in DMG" >&2
    exit 1
fi
hdiutil detach "$MNT" >/dev/null

(cd "$ROOT/dist" && shasum -a 256 "$(basename "$DMG")" "$(basename "$ZIP")" > "$(basename "$SUMS")")

echo "Created and verified Gatekeeper-safe DMG: $DMG"
echo "Created ZIP: $ZIP"
cat "$SUMS"
