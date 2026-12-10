# M02 Print, the iOS app

A SwiftUI app that prints text, landscape (sideways) text, banners and photos on the M02 over Bluetooth LE.
Landscape text, the custom font size (8–360 dots) and the Markdown switch (on by default) match the CLI's `-l`, `--size` and `-m`.
It also appears in the share sheet as **M02 Print**, so photos, text and links can be printed from any app,
and it has a Shortcuts action, **Print a Label on M02**, with the Siri phrase "Print a banner with M02 Print".
It is a port of `../phomemo_cli.py` and uses the same BLE timing and raster format.

| File | What it does |
|------|--------------|
| `Phomemo/Raster.swift` | Autocontrast, Floyd-Steinberg, rotation, and the GS v 0 encoder (pure Foundation) |
| `Phomemo/Render.swift` | Text, landscape text, banner and photo rendering with UIKit |
| `Phomemo/Printer.swift` | CoreBluetooth scan, connect and throttled send |
| `Phomemo/PhomemoApp.swift` | App entry point |
| `Phomemo/PrintIntent.swift` | Shortcuts action and Siri phrases (app only) |
| `Phomemo/Assets.xcassets` | App icon, drawn by `icons/draw_icons.py` (design A) |
| `Phomemo/ContentView.swift` | The one screen: mode picker, input, preview, Print (shared with the extension) |
| `ShareExtension/` | Share sheet entry: loads the shared item and shows the same screen |
| `RasterCheck/main.swift` | Self-check for `Raster.swift` that runs on the Mac |

The Xcode project uses synchronized folders, so new files in `Phomemo/` are picked up by both the app and the
Share extension (except `PhomemoApp.swift`, `PrintIntent.swift` and the asset catalog). The extension prints by itself, so no App Group is needed.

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

The CLI's `--small-image` modes (photos are always scaled to the tape width),
and the serial transport.
