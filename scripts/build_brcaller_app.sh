#!/bin/zsh
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
VERSION="0.4.0"
BUILD_NUM="30"
APP="$ROOT/dist/BR-Caller.app"
ICONSET="$ROOT/.cache/BRCallerAppIcon.iconset"
ICNS="$ROOT/.cache/BRCallerAppIcon.icns"

mkdir -p "$ROOT/dist" "$ROOT/.cache"

echo "1/4 Building frontend production bundle..."
(cd "$ROOT/web" && npm run build >/dev/null)

echo "2/4 Generating BR-Caller AppIcon.icns..."
PY_RUNNER="python3"
if [[ -x "$ROOT/.venv/bin/python" ]]; then
  PY_RUNNER="$ROOT/.venv/bin/python"
fi

"$PY_RUNNER" - <<PY
import shutil, subprocess
from pathlib import Path
from PIL import Image, ImageDraw

iconset = Path("$ICONSET")
if iconset.exists():
    shutil.rmtree(iconset)
iconset.mkdir(parents=True, exist_ok=True)

def draw_brcaller_icon(size: int) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    pad = max(2, int(size * 0.07))
    radius = int(size * 0.225)
    d.rounded_rectangle(
        [pad, pad, size - pad, size - pad],
        radius=radius,
        fill=(18, 28, 45, 255),
        outline=(52, 211, 153, 210),
        width=max(1, int(size * 0.022)),
    )
    well = int(size * 0.20)
    d.ellipse(
        [well, well, size - well, size - well],
        fill=(16, 185, 129, 48),
        outline=(52, 211, 153, 220),
        width=max(1, int(size * 0.018)),
    )
    cx = size / 2.0
    cy = size / 2.0
    heights = [0.16, 0.30, 0.42, 0.28, 0.16]
    bar_w = max(2, int(size * 0.058))
    spacing = size * 0.095
    for i, h_frac in enumerate(heights):
        bx = cx + (i - 2) * spacing
        bh = max(3, int(size * h_frac))
        color = (250, 204, 21, 255) if i == 2 else (52, 211, 153, 255)
        d.rounded_rectangle(
            [bx - bar_w / 2, cy - bh / 2, bx + bar_w / 2, cy + bh / 2],
            radius=max(1, bar_w // 2),
            fill=color,
        )
    return img

for s in (16, 32, 128, 256, 512):
    draw_brcaller_icon(s).save(iconset / f"icon_{s}x{s}.png")
    draw_brcaller_icon(s * 2).save(iconset / f"icon_{s}x{s}@2x.png")

subprocess.run(["/usr/bin/iconutil", "-c", "icns", str(iconset), "-o", "$ICNS"], check=True)
PY

echo "3/4 Compiling native macOS Swift application bundle (BR-Caller.app)..."
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources/app"

/usr/bin/swiftc -O \
  -DBRCALLER_STANDALONE \
  -target arm64-apple-macos13.0 \
  "$ROOT/macos/BRCallerApp.swift" \
  -o "$APP/Contents/MacOS/BRCaller"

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
  <string>BR-Caller</string>
  <key>CFBundleExecutable</key>
  <string>BRCaller</string>
  <key>CFBundleIconFile</key>
  <string>AppIcon</string>
  <key>CFBundleIdentifier</key>
  <string>studio.ternara.brcaller</string>
  <key>CFBundleName</key>
  <string>BR-Caller</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>CFBundleShortVersionString</key>
  <string>${VERSION}</string>
  <key>CFBundleVersion</key>
  <string>${BUILD_NUM}</string>
  <key>CFBundleGetInfoString</key>
  <string>BR-Caller ${VERSION} — Built by Ternara Studio</string>
  <key>NSHumanReadableCopyright</key>
  <string>© 2026 Ternara Studio. All rights reserved.</string>
  <key>LSApplicationCategoryType</key>
  <string>public.app-category.productivity</string>
  <key>LSMinimumSystemVersion</key>
  <string>13.0</string>
  <key>NSHighResolutionCapable</key>
  <true/>
  <key>NSMicrophoneUsageDescription</key>
  <string>BR-Caller от Ternara Studio использует микрофон для диктовки задач телефонному агенту и записи образца вашего голоса.</string>
</dict>
</plist>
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
/usr/bin/codesign --force --options runtime --entitlements "$ROOT/macos/BRCaller.entitlements" --sign - "$APP"
/usr/bin/codesign --verify --deep --strict "$APP"

echo "Built standalone BR-Caller app: $APP"
