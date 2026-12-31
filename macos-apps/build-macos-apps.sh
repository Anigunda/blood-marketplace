#!/usr/bin/env sh
# Builds native macOS .app bundles & drag-and-drop .dmg installers for BloodFlow and BloodSheet.
# Requires: swiftc (Xcode Command Line Tools), hdiutil, iconutil, python3, and compiled Blood binaries.
set -eu

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
APP_DIR="$ROOT/macos-apps"
OUT_DIR="${1:-$ROOT/dist}"
VERSION="${BLOOD_VERSION:-0.4.0}"
ARCH="$(uname -m)"
[ "$ARCH" = "aarch64" ] && ARCH="arm64"

mkdir -p "$APP_DIR/build" "$OUT_DIR"

for bin in bloodflow/bloodflow bloodsheet/bloodsheet bloodframe/bloodframe; do
  if [ ! -x "$ROOT/$bin" ]; then
    echo "error: missing compiled binary $ROOT/$bin — run 'make build' first." >&2
    exit 1
  fi
done

echo "== Compiling Swift WKWebView host binary =="
HOST_BIN="$APP_DIR/build/BloodAppHost"
swiftc -O "$APP_DIR/BloodAppHost.swift" -framework Cocoa -framework WebKit -framework Security -o "$HOST_BIN"
strip "$HOST_BIN" 2>/dev/null || true

# Generate clean macOS .icns icons via CoreGraphics (Python + Swift)
make_icon() {
  KIND="$1"
  ICNS_OUT="$2"
  ICONSET="$APP_DIR/build/${KIND}.iconset"
  rm -rf "$ICONSET"
  mkdir -p "$ICONSET"
  swift - "$KIND" "$ICONSET" <<'SWIFT'
import Cocoa
let kind = CommandLine.arguments[1]
let dir = CommandLine.arguments[2]
let sizes: [(Int, String)] = [
    (16, "icon_16x16.png"), (32, "icon_16x16@2x.png"),
    (32, "icon_32x32.png"), (64, "icon_32x32@2x.png"),
    (128, "icon_128x128.png"), (256, "icon_128x128@2x.png"),
    (256, "icon_256x256.png"), (512, "icon_256x256@2x.png"),
    (512, "icon_512x512.png"), (1024, "icon_512x512@2x.png")
]
for (px, name) in sizes {
    let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: px, pixelsHigh: px,
                               bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                               colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
    let s = CGFloat(px)
    let pad = s * 0.08
    let rect = NSRect(x: pad, y: pad, width: s - pad * 2, height: s - pad * 2)
    let bg = NSBezierPath(roundedRect: rect, xRadius: s * 0.22, yRadius: s * 0.22)
    let grad = NSGradient(starting: NSColor(calibratedRed: 0.12, green: 0.12, blue: 0.15, alpha: 1),
                          ending: NSColor(calibratedRed: 0.05, green: 0.05, blue: 0.07, alpha: 1))!
    grad.draw(in: bg, angle: -90)

    // Subtle crisp edge
    NSColor(calibratedWhite: 1.0, alpha: 0.12).setStroke()
    bg.lineWidth = max(1.0, s * 0.012)
    bg.stroke()

    let crimson = NSColor(calibratedRed: 0.88, green: 0.11, blue: 0.28, alpha: 1)
    let white = NSColor(calibratedWhite: 0.96, alpha: 1)

    if kind == "bloodflow" {
        // Connected workflow nodes glyph
        white.setStroke()
        let line = NSBezierPath()
        line.lineWidth = max(1.5, s * 0.055)
        line.lineCapStyle = .round
        line.move(to: NSPoint(x: s * 0.30, y: s * 0.50))
        line.curve(to: NSPoint(x: s * 0.70, y: s * 0.66),
                   controlPoint1: NSPoint(x: s * 0.50, y: s * 0.50),
                   controlPoint2: NSPoint(x: s * 0.50, y: s * 0.66))
        line.move(to: NSPoint(x: s * 0.30, y: s * 0.50))
        line.curve(to: NSPoint(x: s * 0.70, y: s * 0.34),
                   controlPoint1: NSPoint(x: s * 0.50, y: s * 0.50),
                   controlPoint2: NSPoint(x: s * 0.50, y: s * 0.34))
        line.stroke()

        let r = s * 0.095
        crimson.setFill()
        NSBezierPath(ovalIn: NSRect(x: s * 0.30 - r, y: s * 0.50 - r, width: r * 2, height: r * 2)).fill()
        white.setFill()
        NSBezierPath(ovalIn: NSRect(x: s * 0.70 - r, y: s * 0.66 - r, width: r * 2, height: r * 2)).fill()
        NSBezierPath(ovalIn: NSRect(x: s * 0.70 - r, y: s * 0.34 - r, width: r * 2, height: r * 2)).fill()
    } else {
        // Crisp 3x3 spreadsheet grid glyph with crimson active cell
        let gx = s * 0.25, gy = s * 0.25, gw = s * 0.50, gh = s * 0.50
        let cellW = gw / 3.0, cellH = gh / 3.0
        let gap = s * 0.025
        for row in 0..<3 {
            for col in 0..<3 {
                let cr = NSRect(x: gx + CGFloat(col) * cellW + gap,
                                y: gy + CGFloat(row) * cellH + gap,
                                width: cellW - gap * 2, height: cellH - gap * 2)
                let p = NSBezierPath(roundedRect: cr, xRadius: s * 0.03, yRadius: s * 0.03)
                if row == 2 && col == 0 {
                    crimson.setFill()
                } else if row == 2 {
                    NSColor(calibratedWhite: 0.94, alpha: 0.88).setFill()
                } else {
                    NSColor(calibratedWhite: 0.94, alpha: 0.22).setFill()
                }
                p.fill()
            }
        }
    }

    NSGraphicsContext.restoreGraphicsState()
    let data = rep.representation(using: .png, properties: [:])!
    try! data.write(to: URL(fileURLWithPath: "\(dir)/\(name)"))
}
SWIFT
  iconutil -c icns "$ICONSET" -o "$ICNS_OUT"
  rm -rf "$ICONSET"
}

build_app() {
  KIND="$1"
  NAME="$2"
  BUNDLE_ID="$3"
  APP_BUNDLE="$APP_DIR/build/${NAME}.app"
  rm -rf "$APP_BUNDLE"
  mkdir -p "$APP_BUNDLE/Contents/MacOS" "$APP_BUNDLE/Contents/Resources"

  cp "$HOST_BIN" "$APP_BUNDLE/Contents/MacOS/$NAME"
  chmod 755 "$APP_BUNDLE/Contents/MacOS/$NAME"

  if [ "$KIND" = "bloodflow" ]; then
    cp "$ROOT/bloodflow/bloodflow" "$APP_BUNDLE/Contents/Resources/bloodflow"
    cp "$ROOT/bloodframe/bloodframe" "$APP_BUNDLE/Contents/Resources/bloodframe"
    cp "$ROOT/bloodsheet/bloodsheet" "$APP_BUNDLE/Contents/Resources/bloodsheet"
    chmod 755 "$APP_BUNDLE/Contents/Resources/bloodflow" "$APP_BUNDLE/Contents/Resources/bloodframe" "$APP_BUNDLE/Contents/Resources/bloodsheet"
  else
    cp "$ROOT/bloodsheet/bloodsheet" "$APP_BUNDLE/Contents/Resources/bloodsheet"
    chmod 755 "$APP_BUNDLE/Contents/Resources/bloodsheet"
  fi

  make_icon "$KIND" "$APP_BUNDLE/Contents/Resources/AppIcon.icns"

  cat > "$APP_BUNDLE/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleDevelopmentRegion</key><string>en</string>
  <key>CFBundleExecutable</key><string>$NAME</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundleIdentifier</key><string>$BUNDLE_ID</string>
  <key>CFBundleInfoDictionaryVersion</key><string>6.0</string>
  <key>CFBundleName</key><string>$NAME</string>
  <key>CFBundleDisplayName</key><string>$NAME</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>$VERSION</string>
  <key>CFBundleVersion</key><string>$VERSION</string>
  <key>LSMinimumSystemVersion</key><string>12.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>BloodAppKind</key><string>$KIND</string>
</dict>
</plist>
PLIST

  codesign --force --deep --sign - "$APP_BUNDLE" >/dev/null 2>&1 || true

  DMG_STAGE="$APP_DIR/build/dmg-${KIND}"
  rm -rf "$DMG_STAGE"
  mkdir -p "$DMG_STAGE"
  cp -R "$APP_BUNDLE" "$DMG_STAGE/"
  ln -s /Applications "$DMG_STAGE/Applications"

  DMG_PATH="$OUT_DIR/${NAME}-v${VERSION}-macos-${ARCH}.dmg"
  rm -f "$DMG_PATH"
  hdiutil create -volname "$NAME" -srcfolder "$DMG_STAGE" -ov -format UDZO "$DMG_PATH" >/dev/null
  rm -rf "$DMG_STAGE"
  echo "Built $DMG_PATH ($(du -h "$DMG_PATH" | awk '{print $1}'))"
}

build_app "bloodflow" "BloodFlow" "io.github.anigunda.bloodflow"
build_app "bloodsheet" "BloodSheet" "io.github.anigunda.bloodsheet"
