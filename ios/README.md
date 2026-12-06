# Phomemo iOS app (v1)

A SwiftUI app that prints text, banners and photos on the M02 over Bluetooth LE.
It is a port of `../phomemo_cli.py` and uses the same BLE timing and raster format.

| File | What it does |
|------|--------------|
| `Phomemo/Raster.swift` | Autocontrast, Floyd-Steinberg, rotation, and the GS v 0 encoder (pure Foundation) |
| `Phomemo/Render.swift` | Text, banner and photo rendering with UIKit |
| `Phomemo/Printer.swift` | CoreBluetooth scan, connect and throttled send |
| `Phomemo/PhomemoApp.swift` | The one screen: mode picker, input, preview, Print |
| `RasterCheck/main.swift` | Self-check for `Raster.swift` that runs on the Mac |

The Xcode project uses a synchronized folder, so new files in `Phomemo/` are picked up automatically.

## Check and build

```sh
swiftc Phomemo/Raster.swift RasterCheck/main.swift -o /tmp/rastercheck && /tmp/rastercheck
xcodebuild -project Phomemo.xcodeproj -scheme Phomemo -destination 'generic/platform=iOS Simulator' CODE_SIGNING_ALLOWED=NO build
```

The simulator has no Bluetooth, so it can show previews but cannot print.

## Running on your iPhone

1. In Xcode, open `Phomemo.xcodeproj`, select the Phomemo target, and open Signing & Capabilities.
   Set Team to your Apple ID (Xcode > Settings > Accounts adds it). The bundle id is
   `com.mindthump.phomemo`; change it if Xcode says it is taken.
2. Connect the iPhone by cable and tap Trust on the phone.
3. On the phone, turn on Settings > Privacy & Security > Developer Mode, then restart it.
4. Pick the iPhone as the run destination and press Run.
5. With a free Apple ID, the first launch is blocked until you trust the developer under
   Settings > General > VPN & Device Management. The install expires after 7 days.

## Not in v1

Markdown text, the CLI's `--small-image` modes (photos are always scaled to the tape width),
the serial transport, a Share extension and Shortcuts.
