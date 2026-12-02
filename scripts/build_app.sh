#!/bin/zsh
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
VERSION="0.6.1"
BUILD_NUM="39"
APP="$ROOT/dist/Ponte.app"
ICONSET="$ROOT/.cache/LiquidGlassIcon.iconset"
ICNS="$ROOT/.cache/LiquidGlassIcon.icns"

mkdir -p "$ROOT/dist" "$ROOT/.cache" "$ROOT/macos/bin"

echo "1/4 Building frontend production bundle..."
(cd "$ROOT/web" && npm run build >/dev/null)

echo "2/4 Generating Retina Apple Liquid Glass AppIcon.icns..."
PY_RUNNER="python3"
if [[ -x "$ROOT/.venv/bin/python" ]]; then
  PY_RUNNER="$ROOT/.venv/bin/python"
elif [[ -x "/Volumes/SSDD/PROGS/br-caller/.venv/bin/python" ]]; then
  PY_RUNNER="/Volumes/SSDD/PROGS/br-caller/.venv/bin/python"
fi

"$PY_RUNNER" - <<PY
import shutil, subprocess
from pathlib import Path
from PIL import Image, ImageDraw

iconset = Path("$ICONSET")
if iconset.exists():
    shutil.rmtree(iconset)
iconset.mkdir(parents=True, exist_ok=True)

def draw_liquid_glass_icon(size: int) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    pad = max(2, int(size * 0.07))
    radius = int(size * 0.23)
    # Deep obsidian Liquid Glass squircle
    d.rounded_rectangle(
        [pad, pad, size - pad, size - pad],
        radius=radius,
        fill=(9, 13, 22, 250),
        outline=(255, 255, 255, 86),
        width=max(1, int(size * 0.018)),
    )
    # Top specular glass rim arc / glow lens
    inner = pad + max(1, int(size * 0.035))
    d.rounded_rectangle(
        [inner, inner, size - inner, int(size * 0.52)],
        radius=max(2, int(radius * 0.82)),
        fill=(120, 175, 255, 28),
        outline=(255, 255, 255, 42),
        width=max(1, int(size * 0.01)),
    )
    # Triptych 3-bar luminous Liquid Glass emblem (Left cyan · Center camera-focus white/indigo · Right emerald)
    cx = size / 2.0
    cy = size * 0.53
    bar_w = max(2, int(size * 0.088))
    gap = size * 0.165
    specs = [
        (-gap, 0.25, (56, 189, 248, 240)),
        (0.0, 0.42, (240, 246, 255, 255)),
        (gap, 0.25, (52, 211, 153, 240)),
    ]
    for dx, h_frac, col in specs:
        bx = cx + dx
        bh = max(4, int(size * h_frac))
        d.rounded_rectangle(
            [bx - bar_w / 2, cy - bh / 2, bx + bar_w / 2, cy + bh / 2],
            radius=max(1, bar_w // 2),
            fill=col,
        )
    # Top 'T' crossbar above center column (T · Translator in T27 OS)
    top_y = int(size * 0.24)
    cross_w = int(size * 0.36)
    cross_h = max(2, int(size * 0.068))
    d.rounded_rectangle(
        [cx - cross_w / 2, top_y - cross_h / 2, cx + cross_w / 2, top_y + cross_h / 2],
        radius=max(1, cross_h // 2),
        fill=(147, 197, 253, 245),
    )
    return img

for s in (16, 32, 128, 256, 512):
    draw_liquid_glass_icon(s).save(iconset / f"icon_{s}x{s}.png")
    draw_liquid_glass_icon(s * 2).save(iconset / f"icon_{s}x{s}@2x.png")

subprocess.run(["/usr/bin/iconutil", "-c", "icns", str(iconset), "-o", "$ICNS"], check=True)
PY

echo "3/4 Compiling native macOS Swift application bundle (Ponte.app + ScreenOCR)..."
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources/app"

/usr/bin/swiftc -O \
  -target arm64-apple-macos13.0 \
  "$ROOT/macos/BRCallerApp.swift" \
  -o "$APP/Contents/MacOS/Ponte"

/usr/bin/swiftc -O \
  -target arm64-apple-macos13.0 \
  "$ROOT/macos/ScreenOCR.swift" \
  -o "$ROOT/macos/bin/ScreenOCR"

cp -X "$ROOT/macos/bin/ScreenOCR" "$APP/Contents/MacOS/ScreenOCR"
chmod +x "$APP/Contents/MacOS/ScreenOCR"

/usr/bin/swiftc -O \
  -target arm64-apple-macos13.0 \
  "$ROOT/macos/BlackHoleStreamer.swift" \
  -o "$ROOT/macos/bin/BlackHoleStreamer"

cp -X "$ROOT/macos/bin/BlackHoleStreamer" "$APP/Contents/MacOS/BlackHoleStreamer"
chmod +x "$APP/Contents/MacOS/BlackHoleStreamer"

if [[ -f "$ROOT/macos/bin/AudioProbe" ]]; then
  cp -X "$ROOT/macos/bin/AudioProbe" "$APP/Contents/MacOS/AudioProbe"
  chmod +x "$APP/Contents/MacOS/AudioProbe"
fi

cp "$ICNS" "$APP/Contents/Resources/AppIcon.icns"
printf 'APPL????' > "$APP/Contents/PkgInfo"

cat > "$APP/Contents/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleDevelopmentRegion</key>
  <string>ru</string>
  <key>CFBundleDisplayName</key>
  <string>Ponte</string>
  <key>CFBundleExecutable</key>
  <string>Ponte</string>
  <key>CFBundleIconFile</key>
  <string>AppIcon</string>
  <key>CFBundleIdentifier</key>
  <string>app.ponte.translator</string>
  <key>CFBundleName</key>
  <string>Ponte</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>CFBundleShortVersionString</key>
  <string>${VERSION}</string>
  <key>CFBundleVersion</key>
  <string>${BUILD_NUM}</string>
  <key>CFBundleGetInfoString</key>
  <string>Ponte ${VERSION} (T · Translator) — Built by Ternara Studio</string>
  <key>NSHumanReadableCopyright</key>
  <string>© 2026 Ternara Studio. All rights reserved.</string>
  <key>LSApplicationCategoryType</key>
  <string>public.app-category.productivity</string>
  <key>LSMinimumSystemVersion</key>
  <string>13.0</string>
  <key>NSHighResolutionCapable</key>
  <true/>
  <key>NSAudioCaptureUsageDescription</key>
  <string>Ponte слышит собеседника из программы звонка (Google Meet, Zoom, браузер, Telegram), чтобы мгновенно переводить разговор на ваш родной язык.</string>
  <key>NSMicrophoneUsageDescription</key>
  <string>Ponte от Ternara Studio использует микрофон для перевода вашей речи в звонок (через BlackHole 2ch) и голосовой диктовки.</string>
  <key>NSScreenCaptureUsageDescription</key>
  <string>Ponte использует захват экрана и системного звука для перевода видеозвонка и считывания кода/задач с экрана в режиме Ко-Пилота собеседования.</string>
</dict>
</plist>
EOF

cat > "$APP/Contents/Resources/Credits.html" <<EOF
<!doctype html>
<html>
<head>
<meta charset="utf-8">
<style>
  body { font-family: -apple-system, BlinkMacSystemFont, sans-serif; font-size: 11.5px; line-height: 1.5; text-align: center; color: #333; margin: 6px 12px; }
  strong { color: #1d369e; }
  .muted { color: #666; font-size: 10.5px; }
</style>
</head>
<body>
  <p>Designed &amp; Engineered by <strong>Ternara Studio</strong></p>
  <p class="muted">Ponte ${VERSION} (T · Translator) — Liquid Glass Call Translator &amp; Interview Co-Pilot<br>Apple Silicon Native · MIT License</p>
</body>
</html>
EOF

cp "$ROOT/pyproject.toml" "$ROOT/.env.example" "$ROOT/README.md" "$ROOT/LICENSE" "$APP/Contents/Resources/app/"
cp -R "$ROOT/src" "$APP/Contents/Resources/app/src"
mkdir -p "$APP/Contents/Resources/app/web"
cp -R "$ROOT/web/dist" "$APP/Contents/Resources/app/web/dist"
mkdir -p "$APP/Contents/Resources/app/samples" "$APP/Contents/Resources/app/calls"
cp "$ROOT/samples/"*.wav "$APP/Contents/Resources/app/samples/" 2>/dev/null || true

xattr -cr "$APP" 2>/dev/null || true
plutil -lint "$APP/Contents/Info.plist" >/dev/null

echo "4/4 Ad-hoc signing and verifying $APP..."
for helper in AudioProbe ScreenOCR BlackHoleStreamer; do
  if [[ -f "$APP/Contents/MacOS/$helper" ]]; then
    /usr/bin/codesign --force --options runtime --entitlements "$ROOT/macos/BRCaller.entitlements" --sign - "$APP/Contents/MacOS/$helper"
  fi
done
/usr/bin/codesign --force --options runtime --entitlements "$ROOT/macos/BRCaller.entitlements" --sign - "$APP"
/usr/bin/codesign --verify --deep --strict "$APP"

echo "Built native macOS app: $APP"
