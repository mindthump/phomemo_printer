// Self-check for Raster.swift, mirroring tests/unit/test_encode_raster.py.
// Runs on the Mac, no simulator needed:
//   swiftc ios/Phomemo/Raster.swift ios/RasterCheck/main.swift -o /tmp/rastercheck && /tmp/rastercheck
import Foundation

let row = printWidth / 8
func blank(_ h: Int, _ v: UInt8 = 255) -> Bitmap {
    Bitmap(width: printWidth, height: h, pixels: [UInt8](repeating: v, count: printWidth * h))
}
func blocks(_ d: Data) -> [Data] {  // split payload back into GS v 0 blocks
    var out: [Data] = [], i = d.startIndex + 2
    while d[i] == 0x1D {
        let lines = Int(d[i + 6]) | Int(d[i + 7]) << 8
        out.append(d[i ..< i + 8 + lines * row]); i += 8 + lines * row
    }
    return out
}

// framing and single block
let p = encodeRaster(blank(10))
assert(p.prefix(2) == Data([0x1B, 0x40]) && p.suffix(3) == Data([0x1B, 0x64, 0x06]))
assert(p.dropFirst(2).prefix(8) == Data([0x1D, 0x76, 0x30, 0x00, UInt8(row), 0, 10, 0]))
assert(p.count == 2 + 8 + 10 * row + 3)

// white prints nothing, black prints everything
assert(Set(blocks(encodeRaster(blank(1)))[0].dropFirst(8)) == [0])
assert(Set(blocks(encodeRaster(blank(1, 0)))[0].dropFirst(8)) == [0xFF])

// long image splits into blocks
let bs = blocks(encodeRaster(blank(maxBlockLines * 2 + 5)))
assert(bs.map { Int($0[$0.startIndex + 6]) | Int($0[$0.startIndex + 7]) << 8 } == [256, 256, 5])

// 0x0a never sent as data: pattern 0000 1010 per byte
let lf = Bitmap(width: printWidth, height: 1,
                pixels: (0..<printWidth).map { [4, 6].contains($0 % 8) ? 0 : 255 })
assert(Set(blocks(encodeRaster(lf))[0].dropFirst(8)) == [0x14])

// rotate CCW: top-left goes to bottom-left
let r = Bitmap(width: 3, height: 2, pixels: [0, 1, 2, 3, 4, 5]).rotatedCCW()
assert(r.width == 2 && r.height == 3 && r.pixels == [2, 5, 1, 4, 0, 3])

// dither keeps only 0/255 and roughly preserves mid-gray
let d = Bitmap(width: 64, height: 64, pixels: [UInt8](repeating: 128, count: 4096)).dithered()
assert(Set(d.pixels).isSubset(of: [0, 255]))
assert(abs(d.pixels.filter { $0 == 0 }.count - 2048) < 100)

print("RasterCheck OK")
