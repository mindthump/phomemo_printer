import UIKit

// Ported from format_text / format_banner / format_image in phomemo_cli.py.
// UIKit's text system handles word wrap and emoji font fallback itself, so the
// CLI's emoji range routing isn't needed here.

enum TextSize: String, CaseIterable, Identifiable {
    case small, medium, large
    var id: Self { self }
    var points: CGFloat { switch self { case .small: 16; case .medium: 22; case .large: 30 } }
}

private let margin: CGFloat = 10
private let bannerStrike: CGFloat = 160

private func font(mono: Bool, bold: Bool, size: CGFloat) -> UIFont {
    // Menlo, not Courier New: Courier's 1-dot strokes print too light on the M02.
    let postscript = mono ? (bold ? "Menlo-Bold" : "Menlo-Regular")
                          : (bold ? "Arial-BoldMT" : "ArialMT")
    return UIFont(name: postscript, size: size)
        ?? (mono ? .monospacedSystemFont(ofSize: size, weight: bold ? .bold : .regular)
                 : .systemFont(ofSize: size, weight: bold ? .bold : .regular))
}

/// Draws into a white opaque canvas at 1 pixel per point and returns it as grayscale.
private func renderGray(width: Int, height: Int, draw: () -> Void) -> Bitmap {
    let format = UIGraphicsImageRendererFormat()
    format.scale = 1
    format.opaque = true
    let size = CGSize(width: width, height: height)
    let image = UIGraphicsImageRenderer(size: size, format: format).image { ctx in
        UIColor.white.setFill()
        ctx.fill(CGRect(origin: .zero, size: size))
        draw()
    }
    return gray(image.cgImage!, width: width, height: height)
}

private func gray(_ cg: CGImage, width: Int, height: Int) -> Bitmap {
    var px = [UInt8](repeating: 255, count: width * height)
    px.withUnsafeMutableBytes { buf in
        let ctx = CGContext(data: buf.baseAddress, width: width, height: height, bitsPerComponent: 8,
                            bytesPerRow: width, space: CGColorSpaceCreateDeviceGray(),
                            bitmapInfo: CGImageAlphaInfo.none.rawValue)!
        ctx.interpolationQuality = .high
        ctx.draw(cg, in: CGRect(x: 0, y: 0, width: width, height: height))
    }
    return Bitmap(width: width, height: height, pixels: px)
}

func renderText(_ text: String, mono: Bool, size: TextSize) -> Bitmap {
    let style = NSMutableParagraphStyle()
    style.lineBreakMode = .byWordWrapping
    let str = NSAttributedString(string: text, attributes: [
        .font: font(mono: mono, bold: false, size: size.points),
        .foregroundColor: UIColor.black,
        .paragraphStyle: style,
    ])
    let textWidth = CGFloat(printWidth) - 2 * margin
    let bounds = str.boundingRect(with: CGSize(width: textWidth, height: .greatestFiniteMagnitude),
                                  options: [.usesLineFragmentOrigin, .usesFontLeading], context: nil)
    let height = max(60, Int(ceil(bounds.height)) + 30)  // 15 px top and bottom, as in the CLI
    return renderGray(width: printWidth, height: height) {
        // Aliased, hinted glyphs like the CLI's 1-bit PIL drawing: thresholding
        // anti-aliased text leaves ragged 1-dot strokes that print faint.
        UIGraphicsGetCurrentContext()?.setShouldAntialias(false)
        str.draw(with: CGRect(x: margin, y: 15, width: textWidth, height: bounds.height),
                 options: [.usesLineFragmentOrigin, .usesFontLeading], context: nil)
    }.thresholded()
}

/// Text drawn large on a horizontal strip, trimmed to ink, scaled so its height
/// fills the tape width, dithered (emoji are color), then rotated to run along the tape.
func renderBanner(_ text: String, mono: Bool) -> Bitmap {
    let line = text.split(whereSeparator: \.isWhitespace).joined(separator: " ")
    let str = NSAttributedString(string: line.isEmpty ? " " : line, attributes: [
        .font: font(mono: mono, bold: true, size: bannerStrike),
        .foregroundColor: UIColor.black,
    ])
    let pad = bannerStrike / 4
    let size = str.size()
    let w = Int(ceil(size.width + 2 * pad)), h = Int(ceil(size.height + 2 * pad))
    let format = UIGraphicsImageRendererFormat()
    format.scale = 1
    format.opaque = true
    let full = UIGraphicsImageRenderer(size: CGSize(width: w, height: h), format: format).image { ctx in
        UIColor.white.setFill()
        ctx.fill(CGRect(x: 0, y: 0, width: w, height: h))
        str.draw(at: CGPoint(x: pad, y: pad))
    }.cgImage!

    var crop = CGRect(x: 0, y: 0, width: w, height: h)
    if let ink = gray(full, width: w, height: h).inkBounds() {
        let m = Int(bannerStrike / 10)
        crop = CGRect(x: ink.x, y: ink.y, width: ink.w, height: ink.h)
            .insetBy(dx: CGFloat(-m), dy: CGFloat(-m))
            .intersection(crop)
    }
    let cropped = full.cropping(to: crop)!
    let scale = Double(printWidth) / Double(cropped.height)
    let outW = max(1, Int(Double(cropped.width) * scale))
    return gray(cropped, width: outW, height: printWidth).autocontrasted().dithered().rotatedCCW()
}

/// Scaled to the tape width (small images are upscaled), autocontrast, dithered.
func renderImage(_ image: UIImage) -> Bitmap {
    let h = max(1, Int(Double(printWidth) * image.size.height / image.size.width))
    return renderGray(width: printWidth, height: h) {
        image.draw(in: CGRect(x: 0, y: 0, width: printWidth, height: h))  // honors EXIF orientation
    }.autocontrasted().dithered()
}

extension Bitmap {
    /// For the on-screen preview.
    var uiImage: UIImage {
        var px = pixels
        let cg = px.withUnsafeMutableBytes { buf in
            CGContext(data: buf.baseAddress, width: width, height: height, bitsPerComponent: 8,
                      bytesPerRow: width, space: CGColorSpaceCreateDeviceGray(),
                      bitmapInfo: CGImageAlphaInfo.none.rawValue)!.makeImage()!
        }
        return UIImage(cgImage: cg)
    }
}
