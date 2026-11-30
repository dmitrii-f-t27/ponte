#!/bin/zsh
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
VERSION="0.3.0"
BUILD_NUM="26"
APP="$ROOT/dist/Ponte.app"
ICONSET="$ROOT/.cache/NeuAppIcon.iconset"
ICNS="$ROOT/.cache/NeuAppIcon.icns"

mkdir -p "$ROOT/dist" "$ROOT/.cache"

echo "1/4 Building frontend production bundle..."
(cd "$ROOT/web" && npm run build >/dev/null)

echo "2/4 Generating Retina Neumorphic AppIcon.icns..."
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

def draw_neu_icon(size: int) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    pad = max(2, int(size * 0.07))
    radius = int(size * 0.225)
    # Soft porcelain Neumorphic squircle body
    d.rounded_rectangle(
        [pad, pad, size - pad, size - pad],
        radius=radius,
        fill=(232, 236, 243, 255),
        outline=(255, 255, 255, 235),
        width=max(1, int(size * 0.022)),
    )
    # Recessed circular dial well
    well = int(size * 0.19)
    d.ellipse(
        [well, well, size - well, size - well],
        fill=(222, 227, 236, 255),
        outline=(198, 206, 219, 255),
        width=max(1, int(size * 0.016)),
    )
    # 5 tactile cobalt + amber waveform bars
    cx = size / 2.0
    cy = size / 2.0
    heights = [0.16, 0.30, 0.42, 0.28, 0.16]
    bar_w = max(2, int(size * 0.058))
    spacing = size * 0.095
    for i, h_frac in enumerate(heights):
        bx = cx + (i - 2) * spacing
        bh = max(3, int(size * h_frac))
        color = (245, 158, 11, 255) if i == 3 else (37, 70, 200, 255)
        d.rounded_rectangle(
            [bx - bar_w / 2, cy - bh / 2, bx + bar_w / 2, cy + bh / 2],
            radius=max(1, bar_w // 2),
            fill=color,
        )
    return img

for s in (16, 32, 128, 256, 512):
    draw_neu_icon(s).save(iconset / f"icon_{s}x{s}.png")
    draw_neu_icon(s * 2).save(iconset / f"icon_{s}x{s}@2x.png")

subprocess.run(["/usr/bin/iconutil", "-c", "icns", str(iconset), "-o", "$ICNS"], check=True)
PY

echo "3/4 Compiling native macOS Swift application bundle (Ponte.app)..."
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources/app"

/usr/bin/swiftc -O \
  -target arm64-apple-macos13.0 \
  "$ROOT/macos/BRCallerApp.swift" \
  -o "$APP/Contents/MacOS/Ponte"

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
  <string>Ponte ${VERSION} — Built by Ternara Studio</string>
  <key>NSHumanReadableCopyright</key>
  <string>© 2026 Ternara Studio. All rights reserved.</string>
  <key>LSApplicationCategoryType</key>
  <string>public.app-category.productivity</string>
  <key>LSMinimumSystemVersion</key>
  <string>13.0</string>
  <key>NSHighResolutionCapable</key>
  <true/>
  <key>NSAudioCaptureUsageDescription</key>
  <string>Ponte слышит собеседников из программы звонка (Google Meet, Zoom, браузер, Telegram, WhatsApp), чтобы перевести разговор на ваш родной язык.</string>
  <key>NSMicrophoneUsageDescription</key>
  <string>Ponte от Ternara Studio использует микрофон для перевода вашей речи в звонок (через BlackHole 2ch), записи образца вашего голоса и голосовой диктовки.</string>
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
  <p class="muted">Ponte ${VERSION} — Multilingual AI Voice Caller, Voice Cloning &amp; Live Call Co-Pilot<br>Apple Silicon Native · MIT License</p>
</body>
</html>
EOF

# Bundle application code, compiled web UI, and prebuilt demo samples inside Resources/app
cp "$ROOT/pyproject.toml" "$ROOT/.env.example" "$ROOT/README.md" "$ROOT/LICENSE" "$APP/Contents/Resources/app/"
cp -R "$ROOT/src" "$APP/Contents/Resources/app/src"
mkdir -p "$APP/Contents/Resources/app/web"
cp -R "$ROOT/web/dist" "$APP/Contents/Resources/app/web/dist"
mkdir -p "$APP/Contents/Resources/app/samples" "$APP/Contents/Resources/app/calls"
cp "$ROOT/samples/"*.wav "$APP/Contents/Resources/app/samples/" 2>/dev/null || true

xattr -cr "$APP" 2>/dev/null || true
plutil -lint "$APP/Contents/Info.plist" >/dev/null

echo "4/4 Ad-hoc signing and verifying $APP..."
if [[ -f "$APP/Contents/MacOS/AudioProbe" ]]; then
  /usr/bin/codesign --force --options runtime --entitlements "$ROOT/macos/BRCaller.entitlements" --sign - "$APP/Contents/MacOS/AudioProbe"
fi
/usr/bin/codesign --force --options runtime --entitlements "$ROOT/macos/BRCaller.entitlements" --sign - "$APP"
/usr/bin/codesign --verify --deep --strict "$APP"

echo "Built native macOS app: $APP"
