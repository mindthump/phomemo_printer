import UIKit

// Ported from format_text / format_banner / format_image in phomemo_cli.py.
// UIKit's text system handles emoji font fallback itself, so the CLI's emoji
// range routing isn't needed here.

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

private func font(mono: Bool, bold: Bool, italic: Bool = false, size: CGFloat) -> UIFont {
    // Menlo, not Courier New: Courier's 1-dot strokes print too light on the M02.
    let style = bold && italic ? 3 : bold ? 1 : italic ? 2 : 0
    let postscript = mono ? ["Menlo-Regular", "Menlo-Bold", "Menlo-Italic", "Menlo-BoldItalic"][style]
                          : ["ArialMT", "Arial-BoldMT", "Arial-ItalicMT", "Arial-BoldItalicMT"][style]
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

// MARK: - Text (format_text in the CLI)

/// A text render: the bitmap, plus a message. With a bitmap the message (if
/// any) is a warning about lines left out in landscape; without one it is the error.
struct TextResult {
    var bitmap: Bitmap?
    var message: String?
}

private struct Run { var text: String; var bold = false; var italic = false }

private enum Block {
    case blank, rule
    case heading(Int, [Run])  // level 1, 2, or 3 for ### and deeper
    case bullet([Run])
    case para([Run])
}

/// **bold** and *italic* runs, as _parse_inline.
private func parseInline(_ s: String) -> [Run] {
    var runs: [Run] = [], rest = s[...]
    for m in s.matches(of: #/\*\*.+?\*\*|\*.+?\*/#) {
        if rest.startIndex < m.range.lowerBound { runs.append(Run(text: String(s[rest.startIndex..<m.range.lowerBound]))) }
        let tok = s[m.range]
        runs.append(tok.hasPrefix("**") && tok.count >= 4
                    ? Run(text: String(tok.dropFirst(2).dropLast(2)), bold: true)
                    : Run(text: String(tok.dropFirst().dropLast()), italic: true))
        rest = s[m.range.upperBound...]
    }
    if !rest.isEmpty { runs.append(Run(text: String(rest))) }
    return runs
}

/// Lines like Python's splitlines() (no empty last line after a final newline).
private func splitLines(_ text: String) -> [String] {
    var lines = text.split(omittingEmptySubsequences: false, whereSeparator: \.isNewline).map(String.init)
    if lines.count > 1, lines.last?.isEmpty == true { lines.removeLast() }
    return lines
}

/// The CLI's Markdown subset: # / ## / ### headers, **bold**, *italic*, - / * bullets, --- rules.
private func parseBlocks(_ text: String, markdown: Bool) -> [Block] {
    splitLines(text).map { raw in
        let s = raw.trimmingCharacters(in: .whitespaces)
        if s.isEmpty { return .blank }
        guard markdown else { return .para([Run(text: raw)]) }
        if ["---", "***", "___"].contains(s) { return .rule }
        if let m = s.wholeMatch(of: #/(#{1,6})\s+(.*)/#) {
            return .heading(min(m.1.count, 3), parseInline(String(m.2)))
        }
        if s.hasPrefix("- ") || s.hasPrefix("* ") { return .bullet(parseInline(String(s.dropFirst(2)))) }
        return .para(parseInline(s))
    }
}

private typealias Word = (text: String, font: UIFont)

private struct Row {
    enum Kind { case blank, rule, text }
    var kind: Kind
    var words: [Word] = []
    var height: Int
    var indent: CGFloat = 0
    var bullet = false
}

private func width(_ s: String, _ f: UIFont) -> CGFloat { (s as NSString).size(withAttributes: [.font: f]).width }

/// Greedy word wrap of styled runs into lines, as _wrap_runs.
private func wrap(_ runs: [Run], fonts: (Bool, Bool) -> UIFont, maxWidth: CGFloat, forceBold: Bool = false) -> [[Word]] {
    let words: [Word] = runs.flatMap { run in
        let f = fonts(run.bold || forceBold, run.italic)
        return run.text.split(whereSeparator: \.isWhitespace).map { (text: String($0), font: f) }
    }
    guard !words.isEmpty else { return [[]] }
    let space = width(" ", fonts(false, false))
    var lines: [[Word]] = [], current: [Word] = [], currentWidth: CGFloat = 0
    for w in words {
        let ww = width(w.text, w.font), extra = current.isEmpty ? 0 : space
        if !current.isEmpty && currentWidth + extra + ww > maxWidth {
            lines.append(current)
            current = [w]; currentWidth = ww
        } else {
            current.append(w); currentWidth += extra + ww
        }
    }
    lines.append(current)
    return lines
}

/// Text on the 384-dot label. Portrait wraps words to the label width.
/// Landscape, as the CLI's -l, prints sideways: lines are not wrapped, the strip
/// is as long as the longest line, and the lines are stacked and centered across
/// the label. Once a line doesn't fit across, it and every line after it are
/// left out (keeping a later, shorter line would print them out of order).
func renderText(_ text: String, mono: Bool, points: CGFloat, markdown: Bool, landscape: Bool) -> TextResult {
    let base = Int(points)
    let b = CGFloat(base)
    let body = { (bold: Bool, italic: Bool) in font(mono: mono, bold: bold, italic: italic, size: b) }
    let h1 = { (bold: Bool, italic: Bool) in font(mono: mono, bold: bold, italic: italic, size: CGFloat(Int(b * 1.5))) }
    let h2 = { (bold: Bool, italic: Bool) in font(mono: mono, bold: bold, italic: italic, size: CGFloat(Int(b * 1.25))) }
    let maxWidth = landscape ? .greatestFiniteMagnitude : CGFloat(printWidth) - 2 * margin
    let bulletIndent = CGFloat(Int(b * 0.9))

    var rows: [Row] = []
    for block in parseBlocks(text, markdown: markdown) {
        switch block {
        case .blank: rows.append(Row(kind: .blank, height: base / 2 + 4))
        case .rule: rows.append(Row(kind: .rule, height: 14))
        case .heading(1, let runs):
            for l in wrap(runs, fonts: h1, maxWidth: maxWidth, forceBold: true) { rows.append(Row(kind: .text, words: l, height: Int(b * 1.5) + 8)) }
        case .heading(2, let runs):
            for l in wrap(runs, fonts: h2, maxWidth: maxWidth, forceBold: true) { rows.append(Row(kind: .text, words: l, height: Int(b * 1.25) + 6)) }
        case .heading(_, let runs):  // ### and deeper: bold at the body size
            for l in wrap(runs, fonts: body, maxWidth: maxWidth, forceBold: true) { rows.append(Row(kind: .text, words: l, height: base + 6)) }
        case .bullet(let runs):
            for (i, l) in wrap(runs, fonts: body, maxWidth: maxWidth - bulletIndent).enumerated() {
                rows.append(Row(kind: .text, words: l, height: base + 6, indent: bulletIndent, bullet: i == 0))
            }
        case .para(let runs):
            for l in wrap(runs, fonts: body, maxWidth: maxWidth) { rows.append(Row(kind: .text, words: l, height: base + 6)) }
        }
    }

    let space = width(" ", body(false, false))
    let pad = 15  // the CLI's top and bottom margins
    var warning: String?
    let canvasW: Int, canvasH: Int, x0: CGFloat, x1: CGFloat
    var y: Int
    if landscape {
        let available = printWidth - 2 * Int(margin)
        var kept = 0, used = 0
        for row in rows {
            if used + row.height > available { break }
            kept += 1; used += row.height
        }
        let dropped = rows[kept...].filter { $0.kind == .text }.map { $0.words.map(\.text).joined(separator: " ") }
        rows = Array(rows[..<kept])
        guard rows.contains(where: { $0.kind == .text }) else {
            return TextResult(message: "At size \(base) not even one line fits across the label. Use a smaller size.")
        }
        if !dropped.isEmpty {
            let shown = dropped.prefix(3).map { "“\($0)”" }.joined(separator: "; ")
            let more = dropped.count > 3 ? " and \(dropped.count - 3) more" : ""
            let count = dropped.count == 1 ? "1 line doesn’t" : "\(dropped.count) lines don’t"
            warning = "\(count) fit across the label at this size and \(dropped.count == 1 ? "was" : "were") left out: \(shown)\(more). Use a smaller size to fit more lines."
        }
        let lineWidth = rows.map { row in
            row.words.isEmpty ? row.indent
                : row.indent + row.words.reduce(0) { $0 + width($1.text, $1.font) } + space * CGFloat(row.words.count - 1)
        }.max() ?? 0
        canvasW = max(60, pad + Int(lineWidth) + pad)
        canvasH = printWidth
        x0 = CGFloat(pad); x1 = CGFloat(canvasW - pad)
        y = (printWidth - used) / 2  // center the block of lines across the label
    } else {
        canvasW = printWidth
        canvasH = max(60, pad + rows.reduce(0) { $0 + $1.height } + pad)
        x0 = margin; x1 = CGFloat(printWidth) - margin
        y = pad
    }

    let bitmap = renderGray(width: canvasW, height: canvasH) {
        // Aliased, hinted glyphs like the CLI's 1-bit PIL drawing: thresholding
        // anti-aliased text leaves ragged 1-dot strokes that print faint.
        UIGraphicsGetCurrentContext()?.setShouldAntialias(false)
        func draw(_ s: String, _ f: UIFont, at x: CGFloat) {
            NSAttributedString(string: s, attributes: [.font: f, .foregroundColor: UIColor.black])
                .draw(at: CGPoint(x: x, y: CGFloat(y)))
        }
        for row in rows {
            switch row.kind {
            case .rule:
                UIColor.black.setFill()
                UIRectFill(CGRect(x: x0, y: CGFloat(y + row.height / 2 - 1), width: x1 - x0, height: 2))
            case .text:
                if row.bullet { draw("•", body(false, false), at: x0) }
                var x = x0 + row.indent
                for w in row.words {
                    draw(w.text, w.font, at: x)
                    x += width(w.text, w.font) + space
                }
            case .blank: break
            }
            y += row.height
        }
    }.thresholded()
    return TextResult(bitmap: landscape ? bitmap.rotatedCCW() : bitmap, message: warning)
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
