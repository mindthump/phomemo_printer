import Foundation

// Pure Foundation (no UIKit) so ios/RasterCheck can compile it on macOS.
// Ported from phomemo_cli.py: autocontrast, Floyd-Steinberg, rotate, encode_raster.

let printWidth = 384
let maxBlockLines = 256

/// 8-bit grayscale image, row-major, 0 = black, 255 = white.
struct Bitmap {
    var width: Int
    var height: Int
    var pixels: [UInt8]

    init(width: Int, height: Int, pixels: [UInt8]) {
        precondition(pixels.count == width * height)
        self.width = width
        self.height = height
        self.pixels = pixels
    }

    /// PIL ImageOps.autocontrast(cutoff=1): drop 1% at each end, stretch the rest to 0...255.
    func autocontrasted() -> Bitmap {
        var hist = [Int](repeating: 0, count: 256)
        for p in pixels { hist[Int(p)] += 1 }
        let cut = pixels.count / 100
        var lo = 0, acc = 0
        while lo < 255 { acc += hist[lo]; if acc > cut { break }; lo += 1 }
        var hi = 255; acc = 0
        while hi > 0 { acc += hist[hi]; if acc > cut { break }; hi -= 1 }
        guard hi > lo else { return self }
        let scale = 255.0 / Double(hi - lo)
        let lut = (0..<256).map { UInt8(max(0, min(255, (Double($0 - lo) * scale).rounded()))) }
        return Bitmap(width: width, height: height, pixels: pixels.map { lut[Int($0)] })
    }

    /// Floyd-Steinberg to pure 0/255, as PIL convert("1") does.
    func dithered() -> Bitmap {
        var err = pixels.map { Float($0) }
        var out = [UInt8](repeating: 255, count: pixels.count)
        for y in 0..<height {
            for x in 0..<width {
                let i = y * width + x
                let old = err[i]
                let new: Float = old < 128 ? 0 : 255
                out[i] = UInt8(new)
                let e = old - new
                if x + 1 < width { err[i + 1] += e * 7 / 16 }
                if y + 1 < height {
                    if x > 0 { err[i + width - 1] += e * 3 / 16 }
                    err[i + width] += e * 5 / 16
                    if x + 1 < width { err[i + width + 1] += e * 1 / 16 }
                }
            }
        }
        return Bitmap(width: width, height: height, pixels: out)
    }

    /// Plain threshold, for text (crisper than dithering anti-aliased edges).
    func thresholded() -> Bitmap {
        Bitmap(width: width, height: height, pixels: pixels.map { $0 < 128 ? 0 : 255 })
    }

    /// 90° counter-clockwise, like PIL Transpose.ROTATE_90.
    func rotatedCCW() -> Bitmap {
        var out = [UInt8](repeating: 255, count: pixels.count)
        for ny in 0..<width {
            for nx in 0..<height {
                out[ny * height + nx] = pixels[nx * width + (width - 1 - ny)]
            }
        }
        return Bitmap(width: height, height: width, pixels: out)
    }

    /// Smallest rect containing non-white pixels, or nil if blank.
    func inkBounds() -> (x: Int, y: Int, w: Int, h: Int)? {
        var minX = width, minY = height, maxX = -1, maxY = -1
        for y in 0..<height {
            for x in 0..<width where pixels[y * width + x] < 255 {
                minX = min(minX, x); maxX = max(maxX, x)
                minY = min(minY, y); maxY = max(maxY, y)
            }
        }
        return maxX < 0 ? nil : (minX, minY, maxX - minX + 1, maxY - minY + 1)
    }
}

/// ESC @, GS v 0 blocks of at most maxBlockLines rows, ESC d 6. Expects a
/// printWidth-wide 0/255 bitmap. Black prints; data byte 0x0a becomes 0x14
/// because the printer reads a bare 0x0a as a line feed.
func encodeRaster(_ bmp: Bitmap) -> Data {
    precondition(bmp.width % 8 == 0)
    let rowBytes = bmp.width / 8
    var data = [UInt8](repeating: 0, count: rowBytes * bmp.height)
    for (i, p) in bmp.pixels.enumerated() where p < 128 {
        data[i / 8] |= 0x80 >> UInt8(i % 8)
    }
    for i in data.indices where data[i] == 0x0A { data[i] = 0x14 }

    var out = Data([0x1B, 0x40])
    for start in stride(from: 0, to: bmp.height, by: maxBlockLines) {
        let lines = min(maxBlockLines, bmp.height - start)
        out += [0x1D, 0x76, 0x30, 0x00, UInt8(rowBytes & 0xFF), UInt8(rowBytes >> 8),
                UInt8(lines & 0xFF), UInt8(lines >> 8)]
        out += data[start * rowBytes ..< (start + lines) * rowBytes]
    }
    out += [0x1B, 0x64, 0x06]
    return out
}
