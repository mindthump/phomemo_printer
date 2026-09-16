#!/usr/bin/env python3
import sys
import argparse
import re
import signal
import time
import serial
from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageOps, UnidentifiedImageError

PORT = "/dev/cu.Mrin_M02"
BAUD = 115200
WIDTH = 384
MARGIN = 10
CONNECT_TIMEOUT = 15  # seconds before giving up on a stalled connect/write
BLACK_WARN_THRESHOLD = 0.85  # warn if a dithered image is at least this fraction black

_INVERT_TABLE = bytes(255 - i for i in range(256))

# Font families resolved by PostScript name (macOS). Each must offer all four
# styles so markdown bold/italic works whichever family is selected.
FONT_FAMILIES = {
    "sans": {
        "regular": "Arial",
        "bold": "Arial Bold",
        "italic": "Arial Italic",
        "bold_italic": "Arial Bold Italic",
    },
    "mono": {
        "regular": "Courier New",
        "bold": "Courier New Bold",
        "italic": "Courier New Italic",
        "bold_italic": "Courier New Bold Italic",
    },
}

SIZE_PRESETS = {"small": 16, "medium": 22, "large": 30}

_INLINE_TOKEN_RE = re.compile(r"(\*\*.+?\*\*|\*.+?\*)")

# Apple's color emoji font only rasterizes at fixed bitmap "strike" sizes; this
# is the largest, giving the sharpest source bitmap before we scale it down.
EMOJI_FONT_NAME = "Apple Color Emoji"
EMOJI_STRIKE_SIZE = 160

# Regular text fonts render unsupported emoji as an empty "tofu" box rather
# than raising, so glyph coverage can't be detected by probing the font --
# these Unicode block ranges are used to route emoji characters to the color
# emoji font instead, everything else to the normal text font.
_EMOJI_RANGES = (
    (0x1F300, 0x1FAFF),  # symbols & pictographs, emoticons, transport, supplemental
    (0x2600, 0x27BF),  # misc symbols & dingbats
    (0x2B00, 0x2BFF),  # misc symbols and arrows (e.g. star)
    (0x1F1E6, 0x1F1FF),  # regional indicators (flag letters)
    (0x1F000, 0x1F0FF),  # mahjong/dominoes/playing cards
    (0xFE00, 0xFE0F),  # variation selectors
    (0x200D, 0x200D),  # zero-width joiner (combines emoji, e.g. family/skin tone)
)


class ConnectTimeout(Exception):
    pass


def _alarm_handler(signum, frame):
    raise ConnectTimeout()


def format_image(img_path: str, small_image_mode: str = "bail") -> Image.Image:
    """Resize arbitrary image to 384px wide with Floyd-Steinberg dithering.

    small_image_mode controls what happens when the source is already
    <= WIDTH px wide: "bail" (default) aborts so it can be investigated,
    "center" prints it at native size centered on the label, "upscale"
    stretches it to fill the width.
    """
    img = Image.open(img_path).convert("L")  # Convert to grayscale first
    orig_w, orig_h = img.size

    if orig_w <= WIDTH:
        print(
            f"Warning: small image ({orig_w}x{orig_h}px; label is {WIDTH}px wide).",
            file=sys.stderr,
        )
        if small_image_mode == "bail":
            print("Aborting (--small-image=bail).", file=sys.stderr)
            sys.exit(1)
        elif small_image_mode == "upscale":
            w_percent = WIDTH / float(orig_w)
            h_size = max(1, int(orig_h * w_percent))
            img = img.resize((WIDTH, h_size), Image.Resampling.LANCZOS)
        else:  # center
            canvas = Image.new("L", (WIDTH, orig_h), color=255)
            canvas.paste(img, ((WIDTH - orig_w) // 2, 0))
            img = canvas
    else:
        # Calculate aspect-ratio correct height
        w_percent = WIDTH / float(orig_w)
        h_size = max(1, int(orig_h * w_percent))
        img = img.resize((WIDTH, h_size), Image.Resampling.LANCZOS)

    # Spread out the tonal range before dithering -- without this, a dark or
    # low-contrast photo dithers to a dense, muddy near-solid-black block.
    img = ImageOps.autocontrast(img, cutoff=1)

    dithered = img.convert("1", dither=Image.Dither.FLOYDSTEINBERG)

    total_px = dithered.size[0] * dithered.size[1]
    black_frac = (dithered.histogram()[0] / total_px) if total_px else 0
    if black_frac > BLACK_WARN_THRESHOLD:
        print(
            f"Warning: this image dithers to {black_frac:.0%} black -- it may print "
            "as a solid/muddy block. Consider a brighter or higher-contrast source image.",
            file=sys.stderr,
        )

    return dithered


def _is_emoji(ch: str) -> bool:
    cp = ord(ch)
    return any(lo <= cp <= hi for lo, hi in _EMOJI_RANGES)


def format_banner(text: str, family: str = "sans") -> Image.Image:
    """Render text sideways as a banner: full label width used for character
    height, running as long as needed in the paper-feed direction. Emoji
    characters are routed to the system color emoji font (regular fonts have
    no emoji glyphs), rendered in color, then flattened to grayscale along
    with everything else before dithering.
    """
    fam = "mono" if family == "mono" else "sans"
    text_font = _load_font(fam, "bold", EMOJI_STRIKE_SIZE)
    emoji_font = ImageFont.truetype(EMOJI_FONT_NAME, EMOJI_STRIKE_SIZE)

    chars = [ch for ch in text if not ch.isspace()] or [" "]
    pad = EMOJI_STRIKE_SIZE // 4
    canvas_h = EMOJI_STRIKE_SIZE + 2 * pad
    total_w = pad
    for ch in chars:
        font = emoji_font if _is_emoji(ch) else text_font
        total_w += int(font.getlength(ch))
    total_w += pad

    canvas = Image.new("RGBA", (max(total_w, 1), canvas_h), (255, 255, 255, 255))
    draw = ImageDraw.Draw(canvas)
    x = pad
    for ch in chars:
        is_emoji = _is_emoji(ch)
        font = emoji_font if is_emoji else text_font
        if is_emoji:
            draw.text((x, pad), ch, font=font, embedded_color=True)
        else:
            draw.text((x, pad), ch, font=font, fill=(0, 0, 0, 255))
        x += int(font.getlength(ch))

    # Trim back down to the actual ink -- the fixed padding above is generous
    # so nothing clips, but leaves an uneven, mostly-blank border to remove.
    bg = Image.new("RGB", canvas.size, (255, 255, 255))
    bbox = ImageChops.difference(canvas.convert("RGB"), bg).getbbox()
    if bbox:
        margin = EMOJI_STRIKE_SIZE // 10
        bbox = (
            max(0, bbox[0] - margin),
            max(0, bbox[1] - margin),
            min(canvas.width, bbox[2] + margin),
            min(canvas.height, bbox[3] + margin),
        )
        canvas = canvas.crop(bbox)

    gray = canvas.convert("L")
    gray = ImageOps.autocontrast(gray, cutoff=1)

    # Scale so the (soon to be rotated) character-height dimension exactly
    # fills the label width, however long that makes the banner.
    scale = WIDTH / gray.height
    scaled = gray.resize((max(1, int(gray.width * scale)), WIDTH), Image.Resampling.LANCZOS)

    dithered = scaled.convert("1", dither=Image.Dither.FLOYDSTEINBERG)
    return dithered.transpose(Image.Transpose.ROTATE_90)


def _load_font(family: str, style: str, size: int) -> ImageFont.FreeTypeFont:
    name = FONT_FAMILIES[family][style]
    try:
        return ImageFont.truetype(name, size)
    except IOError:
        return ImageFont.load_default()


def _parse_inline(text: str):
    """Split a line into (text, bold, italic) runs from **bold** / *italic* markers."""
    runs = []
    for chunk in _INLINE_TOKEN_RE.split(text):
        if not chunk:
            continue
        if chunk.startswith("**") and chunk.endswith("**") and len(chunk) >= 4:
            runs.append((chunk[2:-2], True, False))
        elif chunk.startswith("*") and chunk.endswith("*") and len(chunk) >= 2:
            runs.append((chunk[1:-1], False, True))
        else:
            runs.append((chunk, False, False))
    return runs


def _parse_markdown_blocks(text: str):
    """A small markdown subset: # / ## headers, **bold**, *italic*, - / * bullets, --- rules."""
    blocks = []
    for raw_line in text.splitlines():
        stripped = raw_line.strip()
        if not stripped:
            blocks.append(("blank", None))
        elif stripped in ("---", "***", "___"):
            blocks.append(("rule", None))
        elif stripped.startswith("## "):
            blocks.append(("h2", _parse_inline(stripped[3:])))
        elif stripped.startswith("# "):
            blocks.append(("h1", _parse_inline(stripped[2:])))
        elif stripped.startswith("- ") or stripped.startswith("* "):
            blocks.append(("bullet", _parse_inline(stripped[2:])))
        else:
            blocks.append(("para", _parse_inline(stripped)))
    return blocks or [("blank", None)]


def _plain_text_blocks(text: str):
    """No markdown parsing -- each line is its own paragraph, styling untouched."""
    lines = text.splitlines() or [""]
    return [("blank", None) if not line.strip() else ("para", [(line, False, False)]) for line in lines]


def _wrap_runs(runs, fonts: dict, max_width: int, force_bold: bool = False):
    """Greedy word-wrap styled runs into lines of (word, font) tuples fitting max_width px."""
    words = []
    for text, bold, italic in runs:
        bold = bold or force_bold
        style = "bold_italic" if bold and italic else "bold" if bold else "italic" if italic else "regular"
        font = fonts[style]
        for word in text.split():
            words.append((word, font))

    if not words:
        return [[]]

    space_w = fonts["regular"].getlength(" ")
    lines, current, current_w = [], [], 0
    for word, font in words:
        w = font.getlength(word)
        extra = space_w if current else 0
        if current and current_w + extra + w > max_width:
            lines.append(current)
            current, current_w = [(word, font)], w
        else:
            current.append((word, font))
            current_w += extra + w
    lines.append(current)
    return lines


def format_text(text: str, family: str = "sans", size: str = "medium", markdown: bool = False) -> Image.Image:
    """Render text onto a 384px canvas with word wrapping.

    family: "sans" (default) or "mono".
    size: "small", "medium" (default), or "large".
    markdown: parse a small markdown subset (headers, bold, italic, bullets, rules).
    """
    fam = "mono" if family == "mono" else "sans"
    base_size = SIZE_PRESETS.get(size, SIZE_PRESETS["medium"])

    body_fonts = {style: _load_font(fam, style, base_size) for style in FONT_FAMILIES[fam]}
    h1_fonts = {style: _load_font(fam, style, int(base_size * 1.5)) for style in FONT_FAMILIES[fam]}
    h2_fonts = {style: _load_font(fam, style, int(base_size * 1.25)) for style in FONT_FAMILIES[fam]}

    max_text_width = WIDTH - 2 * MARGIN
    bullet_indent = int(base_size * 0.9)

    blocks = _parse_markdown_blocks(text) if markdown else _plain_text_blocks(text)

    rows = []  # each: (kind, words/None, line_height, indent, bullet)
    for kind, runs in blocks:
        if kind == "blank":
            rows.append(("blank", None, int(base_size * 0.5) + 4, 0, False))
        elif kind == "rule":
            rows.append(("rule", None, 14, 0, False))
        elif kind == "h1":
            lh = int(base_size * 1.5) + 8
            for wline in _wrap_runs(runs, h1_fonts, max_text_width, force_bold=True):
                rows.append(("text", wline, lh, 0, False))
        elif kind == "h2":
            lh = int(base_size * 1.25) + 6
            for wline in _wrap_runs(runs, h2_fonts, max_text_width, force_bold=True):
                rows.append(("text", wline, lh, 0, False))
        elif kind == "bullet":
            lh = base_size + 6
            for i, wline in enumerate(_wrap_runs(runs, body_fonts, max_text_width - bullet_indent)):
                rows.append(("text", wline, lh, bullet_indent, i == 0))
        else:  # para
            lh = base_size + 6
            for wline in _wrap_runs(runs, body_fonts, max_text_width):
                rows.append(("text", wline, lh, 0, False))

    top_margin, bottom_margin = 15, 15
    total_height = max(60, top_margin + sum(lh for _, _, lh, _, _ in rows) + bottom_margin)

    img = Image.new("1", (WIDTH, total_height), color=1)
    draw = ImageDraw.Draw(img)

    y = top_margin
    for kind, words, lh, indent, bullet in rows:
        if kind == "rule":
            mid = y + lh // 2
            draw.line((MARGIN, mid, WIDTH - MARGIN, mid), fill=0, width=2)
        elif kind == "text":
            x = MARGIN + indent
            if bullet:
                draw.text((MARGIN, y), "•", fill=0, font=body_fonts["regular"])
            space_w = body_fonts["regular"].getlength(" ")
            for word, font in words:
                draw.text((x, y), word, fill=0, font=font)
                x += font.getlength(word) + space_w
        y += lh

    return img


def encode_raster(img: Image.Image) -> bytearray:
    """Convert a 1-bit image into Phomemo ESC/POS raster payload."""
    width, height = img.size
    bytes_per_row = width // 8

    buf = bytearray()
    buf.extend(b"\x1b\x40")  # ESC @ (Initialize)

    # GS v 0 raster header
    xL, xH = bytes_per_row & 0xFF, (bytes_per_row >> 8) & 0xFF
    yL, yH = height & 0xFF, (height >> 8) & 0xFF
    buf.extend(b"\x1d\x76\x30\x00")
    buf.extend(bytes([xL, xH, yL, yH]))

    # Pack pixels. PIL's "1" mode already stores rows as packed bits
    # (bit=1 -> white/255, bit=0 -> black/0), matching bytes_per_row exactly
    # since WIDTH is a multiple of 8, so no per-row padding to strip. We just
    # need to invert the bits so black pixels (0) become 1 (print) instead.
    buf.extend(img.tobytes().translate(_INVERT_TABLE))

    # Feed paper (ESC d 4 lines) + extra margin feed
    buf.extend(b"\x1b\x64\x06")
    return buf


def send_to_printer(payload: bytearray):
    print(f"Connecting to {PORT} (giving up after {CONNECT_TIMEOUT}s)...")
    old_handler = signal.signal(signal.SIGALRM, _alarm_handler)
    signal.alarm(CONNECT_TIMEOUT)
    t0 = time.time()
    try:
        with serial.Serial(PORT, BAUD, timeout=5, write_timeout=CONNECT_TIMEOUT) as ser:
            print(f"Connected in {time.time() - t0:.2f}s. Writing {len(payload)} bytes...")
            ser.write(payload)
            ser.flush()
    except ConnectTimeout:
        print(
            f"Error: timed out after {CONNECT_TIMEOUT}s talking to {PORT}. "
            "This looks like a printer/Bluetooth connection problem, not a code bug -- "
            "check that the printer is powered on, paired, and in range.",
            file=sys.stderr,
        )
        sys.exit(1)
    except serial.SerialException as e:
        print(f"Error: could not open or write to {PORT}: {e}", file=sys.stderr)
        sys.exit(1)
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, old_handler)
    print(f"Done! ({time.time() - t0:.2f}s total)")


def main():
    parser = argparse.ArgumentParser(description="Print images or text to Phomemo M02 via serial")
    parser.add_argument("-i", "--image", help="Path to image file (PNG/JPG)")
    parser.add_argument("-t", "--text", help="Text string to print")
    parser.add_argument("-f", "--file", help="Path to text file to print")
    parser.add_argument(
        "--banner",
        help="Print a short string sideways as a banner, filling the full label "
        "width and running as long as needed. Supports emoji.",
    )
    parser.add_argument(
        "--small-image",
        choices=["center", "upscale", "bail"],
        default="bail",
        help="How to handle images already <= label width: bail out (default), "
        "center at native size, or upscale to fill the width",
    )
    parser.add_argument("--mono", action="store_true", help="Use a monospace font instead of the default sans-serif")
    parser.add_argument(
        "--size", choices=["small", "medium", "large"], default="medium", help="Text size (default: medium)"
    )
    parser.add_argument(
        "-m",
        "--markdown",
        action="store_true",
        help="Parse text as a simplified Markdown subset (# / ## headers, **bold**, "
        "*italic*, - bullets, --- rule)",
    )

    args = parser.parse_args()
    family = "mono" if args.mono else "sans"

    if args.image:
        try:
            img = format_image(args.image, small_image_mode=args.small_image)
        except (FileNotFoundError, IsADirectoryError):
            print(f"Error: image file not found: {args.image}", file=sys.stderr)
            sys.exit(1)
        except UnidentifiedImageError:
            print(f"Error: not a recognizable image file: {args.image}", file=sys.stderr)
            sys.exit(1)
    elif args.banner:
        img = format_banner(args.banner, family=family)
    elif args.text:
        img = format_text(args.text, family=family, size=args.size, markdown=args.markdown)
    elif args.file:
        try:
            with open(args.file, "r") as f:
                content = f.read()
        except (FileNotFoundError, IsADirectoryError):
            print(f"Error: text file not found: {args.file}", file=sys.stderr)
            sys.exit(1)
        img = format_text(content, family=family, size=args.size, markdown=args.markdown)
    else:
        # Read from standard input pipe
        if not sys.stdin.isatty():
            img = format_text(sys.stdin.read(), family=family, size=args.size, markdown=args.markdown)
        else:
            parser.print_help()
            sys.exit(1)

    payload = encode_raster(img)
    send_to_printer(payload)


if __name__ == "__main__":
    main()
