import UIKit

// Ported from format_text / format_banner / format_image in phomemo_cli.py.
// UIKit's text system handles word wrap and emoji font fallback itself, so the
// CLI's emoji range routing isn't needed here.

enum TextSize: String, CaseIterable, Identifiable {
    case small, medium, large, custom
    var id: Self { self }
    /// The preset's font size in dots; nil for custom.
    var points: CGFloat? { switch self { case .small: 16; case .medium: 22; case .large: 30; case .custom: nil } }
}

/// Font sizes allowed for a custom size, in dots (the CLI's --size limits).
let fontSizeRange: ClosedRange<CGFloat> = 8...360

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

func renderText(_ text: String, mono: Bool, points: CGFloat) -> Bitmap {
    let style = NSMutableParagraphStyle()
    style.lineBreakMode = .byWordWrapping
    let str = NSAttributedString(string: text, attributes: [
        .font: font(mono: mono, bold: false, size: points),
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

/// A landscape render: the bitmap, plus a message. With a bitmap the message
/// (if any) is a warning about dropped lines; without one it is the error.
struct LandscapeResult {
    var bitmap: Bitmap?
    var message: String?
}

/// Text printed sideways, as the CLI's -l/--landscape: each line runs along the
/// strip without wrapping, the strip is as long as the longest line, and the
/// lines are stacked and centred across the label. Once a line doesn't fit
/// across, it and every line after it are dropped (keeping a later, shorter
/// line would print them out of order).
func renderLandscape(_ text: String, mono: Bool, points: CGFloat) -> LandscapeResult {
    let base = Int(points)
    let attrs: [NSAttributedString.Key: Any] = [
        .font: font(mono: mono, bold: false, size: CGFloat(base)),
        .foregroundColor: UIColor.black,
    ]

    // One row per input line, like Python's splitlines(); whitespace inside a
    // line collapses to single spaces. nil is a blank line.
    var lines = text.split(omittingEmptySubsequences: false, whereSeparator: \.isNewline)
    if lines.count > 1, lines.last?.isEmpty == true { lines.removeLast() }
    let rows = lines.map { line -> (text: String?, height: Int) in
        let words = line.split(whereSeparator: \.isWhitespace).joined(separator: " ")
        return words.isEmpty ? (text: nil, height: base / 2 + 4) : (text: words, height: base + 6)
    }

    var kept = 0, used = 0
    for row in rows {
        if used + row.height > printWidth - 2 * Int(margin) { break }
        kept += 1
        used += row.height
    }
    let dropped = rows[kept...].compactMap(\.text)
    guard rows[..<kept].contains(where: { $0.text != nil }) else {
        return LandscapeResult(message: "At size \(base) not even one line fits across the label. Use a smaller size.")
    }
    var warning: String?
    if !dropped.isEmpty {
        let shown = dropped.prefix(3).map { "“\($0)”" }.joined(separator: "; ")
        let more = dropped.count > 3 ? " and \(dropped.count - 3) more" : ""
        let count = dropped.count == 1 ? "1 line doesn’t" : "\(dropped.count) lines don’t"
        warning = "\(count) fit across the label at this size and \(dropped.count == 1 ? "was" : "were") left out: \(shown)\(more). Use a smaller size to fit more lines."
    }

    let strs = rows[..<kept].map { row in row.text.map { NSAttributedString(string: $0, attributes: attrs) } }
    let lineWidth = strs.map { $0.map { Int(ceil($0.size().width)) } ?? 0 }.max() ?? 0
    let pad = 15  // along the strip, as the CLI's top and bottom margins
    let length = max(60, pad + lineWidth + pad)
    let bitmap = renderGray(width: length, height: printWidth) {
        UIGraphicsGetCurrentContext()?.setShouldAntialias(false)
        var y = (printWidth - used) / 2  // centre the block of lines across the label
        for (str, row) in zip(strs, rows) {
            str?.draw(at: CGPoint(x: pad, y: y))
            y += row.height
        }
    }.thresholded().rotatedCCW()
    return LandscapeResult(bitmap: bitmap, message: warning)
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
