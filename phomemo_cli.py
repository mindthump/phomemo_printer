#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["bleak>=2.0", "pillow", "pyserial"]
# ///
import argparse
import asyncio
import re
import signal
import sys
import time

from bleak import BleakClient, BleakScanner
from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageOps, UnidentifiedImageError

# Bluetooth LE (default transport). Values proven on hardware with m02_ble_probe.py.
BLE_NAME_PREFIXES = ("Mr.in_M02", "M02")
BLE_WRITE_CHAR = "0000ff02-0000-1000-8000-00805f9b34fb"
BLE_NOTIFY_CHAR = "0000ff03-0000-1000-8000-00805f9b34fb"  # status: paper/cover/heat
BLE_CHUNK = 128  # bytes per write; capped at mtu-3 once connected
BLE_PACE_S = 0.020  # delay between writes; raise if output garbles or truncates
BLE_SCAN_TIMEOUT = 10
BLE_WRITE_TIMEOUT = 5  # seconds for a single chunk write before giving up
BLE_SETTLE_S = 2.0  # minimum wait after the last write; printer drops the job if we disconnect too soon
# The M02 has a small buffer and no reliable flow control over BLE, so we never
# let the sent data get more than BLE_LEAD_ROWS ahead of an estimated print
# rate, and stay connected until the estimated print time has elapsed. Long
# banners lost their tail (the start of the text) without this.
BLE_PRINT_ROWS_PER_S = 80  # conservative (~10 mm/s at 8 dots/mm); raise if prints are slow
BLE_LEAD_ROWS = 256  # how far ahead of the printhead we may send

# Classic Bluetooth serial (fallback, --serial).
PORT = "/dev/cu.Mrin_M02"
BAUD = 115200
WIDTH = 384
MARGIN = 10
CONNECT_TIMEOUT = 15  # seconds before giving up on opening the port
BLOCK_WRITE_TIMEOUT = 15  # seconds before giving up on a single stalled raster block
MAX_BLOCK_LINES = 256  # printer buffer limit per GS v 0 block (per vivier/phomemo-tools)
BLACK_WARN_THRESHOLD = 0.85  # warn if a dithered image is at least this fraction black

# Invert bits (PIL white=1 -> printer black=1), then remap 0x0a -> 0x14.
_RASTER_TABLE = bytes(0x14 if (255 - i) == 0x0A else 255 - i for i in range(256))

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
        # Menlo, not Courier New: Courier's 1-dot strokes print too light on the M02.
        # Its four styles are faces of one .ttc file, so these are (file, index).
        "regular": ("Menlo.ttc", 0),
        "bold": ("Menlo.ttc", 1),
        "italic": ("Menlo.ttc", 2),
        "bold_italic": ("Menlo.ttc", 3),
    },
}

SIZE_PRESETS = {"small": 16, "medium": 22, "large": 30}

_INLINE_TOKEN_RE = re.compile(r"(\*\*.+?\*\*|\*.+?\*)")
_HEADING_RE = re.compile(r"(#{1,6})\s+(.*)")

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

    # Collapse any whitespace run (incl. newlines/tabs) to a single space so
    # word gaps survive; the text font supplies the space width.
    chars = list(" ".join(text.split())) or [" "]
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
    entry = FONT_FAMILIES[family][style]
    name, index = entry if isinstance(entry, tuple) else (entry, 0)
    try:
        return ImageFont.truetype(name, size, index=index)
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
    """A small markdown subset: # / ## / ### headers (#### and deeper count as ###), **bold**, *italic*, - / * bullets, --- rules."""
    blocks = []
    for raw_line in text.splitlines():
        stripped = raw_line.strip()
        if not stripped:
            blocks.append(("blank", None))
        elif stripped in ("---", "***", "___"):
            blocks.append(("rule", None))
        elif heading := _HEADING_RE.fullmatch(stripped):
            level = min(len(heading[1]), 3)
            blocks.append((f"h{level}", _parse_inline(heading[2])))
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


def _row_width(words, indent: int, space_w: float) -> int:
    """Pixel width of one laid-out row of (word, font) tuples."""
    if not words:
        return indent
    return int(indent + sum(font.getlength(w) for w, font in words) + space_w * (len(words) - 1))


def _row_text(words) -> str:
    return " ".join(w for w, _ in words or [])


def _fit_across(rows, available: int):
    """Keep rows, in order, while they fit in `available` px; warn about the rest.

    Landscape stacks lines across the label width, so once one row doesn't
    fit, it and every row after it are dropped (keeping a later, shorter row
    would print lines out of order).
    """
    kept, used = [], 0
    for row in rows:
        if used + row[2] > available:
            break
        kept.append(row)
        used += row[2]
    dropped = [r for r in rows[len(kept) :] if r[0] == "text"]
    if dropped:
        shown = "; ".join(repr(_row_text(r[1])) for r in dropped[:3])
        more = f" and {len(dropped) - 3} more" if len(dropped) > 3 else ""
        print(
            f"Warning: {len(dropped)} line(s) don't fit across the label at this size "
            f"and were dropped: {shown}{more}. Use a smaller --size to fit more lines.",
            file=sys.stderr,
        )
    return kept, used


def format_text(
    text: str,
    family: str = "sans",
    size: str | int = "medium",
    markdown: bool = False,
    landscape: bool = False,
) -> Image.Image:
    """Render text onto a 384px canvas with word wrapping.

    family: "sans" (default) or "mono".
    size: "small", "medium" (default), "large", or a pixel size as an int.
    markdown: parse a small markdown subset (headers, bold, italic, bullets, rules).
    landscape: print sideways instead. Lines are not wrapped: each one runs
        along the strip, the strip is as long as the longest line, and lines
        are stacked across the label width. Lines that don't fit across the
        width are dropped with a warning.
    """
    fam = "mono" if family == "mono" else "sans"
    base_size = size if isinstance(size, int) else SIZE_PRESETS.get(size, SIZE_PRESETS["medium"])

    body_fonts = {style: _load_font(fam, style, base_size) for style in FONT_FAMILIES[fam]}
    h1_fonts = {style: _load_font(fam, style, int(base_size * 1.5)) for style in FONT_FAMILIES[fam]}
    h2_fonts = {style: _load_font(fam, style, int(base_size * 1.25)) for style in FONT_FAMILIES[fam]}

    # Landscape lines run along the strip, which has no length limit, so they never wrap.
    max_text_width = float("inf") if landscape else WIDTH - 2 * MARGIN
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
        elif kind == "h3":  # bold at the body size
            lh = base_size + 6
            for wline in _wrap_runs(runs, body_fonts, max_text_width, force_bold=True):
                rows.append(("text", wline, lh, 0, False))
        elif kind == "bullet":
            lh = base_size + 6
            for i, wline in enumerate(_wrap_runs(runs, body_fonts, max_text_width - bullet_indent)):
                rows.append(("text", wline, lh, bullet_indent, i == 0))
        else:  # para
            lh = base_size + 6
            for wline in _wrap_runs(runs, body_fonts, max_text_width):
                rows.append(("text", wline, lh, 0, False))

    space_w = body_fonts["regular"].getlength(" ")
    top_margin, bottom_margin = 15, 15

    if landscape:
        # Draw on a canvas that is the label width tall and as long as the
        # longest line, then rotate it like a banner.
        rows, used = _fit_across(rows, WIDTH - 2 * MARGIN)
        if not any(kind == "text" for kind, *_ in rows):
            print(
                f"Error: at size {base_size}px not even one line fits across the label. "
                "Use a smaller --size.",
                file=sys.stderr,
            )
            sys.exit(1)
        line_w = max(_row_width(words, indent, space_w) for _, words, _, indent, _ in rows)
        canvas_w = max(60, top_margin + line_w + bottom_margin)
        canvas_h = WIDTH
        x0, x1 = top_margin, canvas_w - bottom_margin
        y = (WIDTH - used) // 2  # center the block of lines across the label
    else:
        canvas_w = WIDTH
        canvas_h = max(60, top_margin + sum(lh for _, _, lh, _, _ in rows) + bottom_margin)
        x0, x1 = MARGIN, WIDTH - MARGIN
        y = top_margin

    img = Image.new("1", (canvas_w, canvas_h), color=1)
    draw = ImageDraw.Draw(img)

    for kind, words, lh, indent, bullet in rows:
        if kind == "rule":
            mid = y + lh // 2
            draw.line((x0, mid, x1, mid), fill=0, width=2)
        elif kind == "text":
            x = x0 + indent
            if bullet:
                draw.text((x0, y), "•", fill=0, font=body_fonts["regular"])
            for word, font in words:
                draw.text((x, y), word, fill=0, font=font)
                x += font.getlength(word) + space_w
        y += lh

    return img.transpose(Image.Transpose.ROTATE_90) if landscape else img


def encode_raster(img: Image.Image) -> list[bytes]:
    """Convert a 1-bit image into Phomemo ESC/POS raster chunks.

    Returns [init, block, block, ..., footer]. Each block is its own GS v 0
    command of at most MAX_BLOCK_LINES rows so long prints don't overflow the
    printer's buffer; send_to_printer writes them one at a time.
    """
    width, height = img.size
    bytes_per_row = width // 8
    xL, xH = bytes_per_row & 0xFF, (bytes_per_row >> 8) & 0xFF

    # Pack pixels. PIL's "1" mode already stores rows as packed bits
    # (bit=1 -> white/255, bit=0 -> black/0), matching bytes_per_row exactly
    # since WIDTH is a multiple of 8, so no per-row padding to strip. Invert
    # the bits so black pixels (0) become 1 (print), and map data bytes of
    # 0x0a to 0x14 -- the printer treats a bare 0x0a as a line feed, which
    # shows up as streaks (same workaround as vivier/phomemo-tools).
    data = img.tobytes().translate(_RASTER_TABLE)

    chunks = [b"\x1b\x40"]  # ESC @ (Initialize)
    for start in range(0, height, MAX_BLOCK_LINES):
        lines = min(MAX_BLOCK_LINES, height - start)
        header = b"\x1d\x76\x30\x00" + bytes([xL, xH, lines & 0xFF, (lines >> 8) & 0xFF])
        chunks.append(header + data[start * bytes_per_row : (start + lines) * bytes_per_row])

    # Feed paper (ESC d 6 lines) for margin
    chunks.append(b"\x1b\x64\x06")
    return chunks


def send_serial(chunks: list[bytes]):
    import serial  # fallback transport only

    total = sum(len(c) for c in chunks)
    print(f"Connecting to {PORT} (giving up after {CONNECT_TIMEOUT}s)...")
    t0 = time.time()

    # SIGALRM guards only the open: a dead Bluetooth link can hang it
    # indefinitely. The write is guarded per block by write_timeout instead,
    # so a long print isn't cut off just because it takes a while.
    old_handler = signal.signal(signal.SIGALRM, _alarm_handler)
    signal.alarm(CONNECT_TIMEOUT)
    try:
        ser = serial.Serial(PORT, BAUD, timeout=5, write_timeout=BLOCK_WRITE_TIMEOUT)
    except ConnectTimeout:
        print(
            f"Error: timed out after {CONNECT_TIMEOUT}s connecting to {PORT}. "
            "This looks like a printer/Bluetooth connection problem, not a code bug -- "
            "check that the printer is powered on, paired, and in range.",
            file=sys.stderr,
        )
        sys.exit(1)
    except serial.SerialException as e:
        print(f"Error: could not open {PORT}: {e}", file=sys.stderr)
        sys.exit(1)
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, old_handler)

    with ser:
        print(f"Connected in {time.time() - t0:.2f}s. Writing {total} bytes in {len(chunks)} chunks...")
        try:
            for chunk in chunks:
                ser.write(chunk)
                ser.flush()
        except serial.SerialTimeoutException:
            print(
                f"Error: printer stopped accepting data (no progress for {BLOCK_WRITE_TIMEOUT}s). "
                "Check that it is still on, in range, and has paper.",
                file=sys.stderr,
            )
            sys.exit(1)
        except serial.SerialException as e:
            print(f"Error: write to {PORT} failed: {e}", file=sys.stderr)
            sys.exit(1)
    print(f"Done! ({time.time() - t0:.2f}s total)")


def _ble_match(dev, adv) -> bool:
    name = adv.local_name or dev.name or ""
    return name.startswith(BLE_NAME_PREFIXES)


async def _send_ble(
    payload: bytes,
    chunk: int = BLE_CHUNK,
    pace: float = BLE_PACE_S,
    rows_per_s: float = BLE_PRINT_ROWS_PER_S,
    verbose: bool = False,
) -> None:
    print(f"Scanning for M02 over Bluetooth LE (giving up after {BLE_SCAN_TIMEOUT}s)...")
    dev = await BleakScanner.find_device_by_filter(_ble_match, timeout=BLE_SCAN_TIMEOUT)
    if dev is None:
        print(
            "Error: M02 not found over BLE. Is it on and in range? If it is connected over "
            "Classic Bluetooth (serial port open, or another app), it may not advertise.",
            file=sys.stderr,
        )
        sys.exit(1)

    bytes_per_row = WIDTH // 8
    total_rows = len(payload) / bytes_per_row  # close enough; headers are tiny
    t_conn = time.monotonic()
    async with BleakClient(dev, timeout=CONNECT_TIMEOUT) as client:
        # mtu_size - 3 is the most one ATT write can carry; never exceed it.
        chunk = min(chunk, client.mtu_size - 3)
        print(
            f"Connected to {dev.name}, MTU {client.mtu_size}, chunk {chunk}B. "
            f"Writing {len(payload)} bytes (~{total_rows:.0f} rows, est. {total_rows / rows_per_s:.0f}s)..."
        )

        def on_status(_char, data: bytearray):
            # "01 01" arrives per chunk as an ack; anything else is worth showing.
            if verbose or bytes(data) != b"\x01\x01":
                print(f"  [{time.monotonic() - t0:6.2f}s] printer status: {data.hex(' ')}")

        t0 = time.monotonic()
        try:
            await asyncio.wait_for(client.start_notify(BLE_NOTIFY_CHAR, on_status), 5)
        except Exception as e:  # notifications are nice-to-have
            print(f"  (no status notifications: {e})")

        t0 = time.monotonic()
        for i in range(0, len(payload), chunk):
            await asyncio.wait_for(
                client.write_gatt_char(BLE_WRITE_CHAR, payload[i : i + chunk], response=False),
                BLE_WRITE_TIMEOUT,
            )
            await asyncio.sleep(pace)
            # Throttle to the printhead: don't get more than BLE_LEAD_ROWS ahead.
            rows_sent = (i + chunk) / bytes_per_row
            ahead = (rows_sent - BLE_LEAD_ROWS) / rows_per_s - (time.monotonic() - t0)
            if ahead > 0:
                await asyncio.sleep(ahead)
        sent_s = time.monotonic() - t0
        if verbose:
            print(f"  sent in {sent_s:.1f}s")

        # Stay connected until the printer has (by estimate) finished.
        remaining = max(BLE_SETTLE_S, total_rows / rows_per_s - sent_s + BLE_SETTLE_S)
        await asyncio.sleep(remaining)
    print(f"Done! ({time.monotonic() - t_conn:.1f}s)")


def send_ble(chunks: list[bytes], rows_per_s: float = BLE_PRINT_ROWS_PER_S, verbose: bool = False):
    try:
        asyncio.run(_send_ble(b"".join(chunks), rows_per_s=rows_per_s, verbose=verbose))
    except TimeoutError:
        print("Error: timed out talking to the printer over BLE. Check that it is on and in range.", file=sys.stderr)
        sys.exit(1)
    except KeyboardInterrupt:
        print("Interrupted; connection released.", file=sys.stderr)
        sys.exit(130)


MIN_FONT_SIZE, MAX_FONT_SIZE = 8, 360


def _size_arg(value: str) -> str | int:
    """--size: a preset name or a font size in dots."""
    if value in SIZE_PRESETS:
        return value
    try:
        n = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"expected {', '.join(SIZE_PRESETS)} or a number of dots, got {value!r}"
        ) from None
    if not MIN_FONT_SIZE <= n <= MAX_FONT_SIZE:
        raise argparse.ArgumentTypeError(f"font size must be {MIN_FONT_SIZE} to {MAX_FONT_SIZE} dots")
    return n


def main(argv=None):
    parser = argparse.ArgumentParser(description="Print images or text to a Phomemo M02 over Bluetooth")
    parser.add_argument(
        "--serial",
        action="store_true",
        help=f"Use the Classic Bluetooth serial port ({PORT}) instead of Bluetooth LE",
    )
    parser.add_argument(
        "--rate",
        type=float,
        default=BLE_PRINT_ROWS_PER_S,
        help=f"BLE: assumed print speed in rows/s, used to throttle sending (default {BLE_PRINT_ROWS_PER_S})",
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="BLE: show every printer status notification")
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
        "--size",
        type=_size_arg,
        default="medium",
        help="Text size: small, medium (default), large, or a font size in dots (e.g. 60)",
    )
    parser.add_argument(
        "-l",
        "--landscape",
        action="store_true",
        help="Print text sideways: each line runs along the strip without wrapping, lines "
        "are stacked across the label, and lines that don't fit across it are dropped",
    )
    parser.add_argument(
        "-m",
        "--markdown",
        action="store_true",
        help="Parse text as a simplified Markdown subset (# / ## headers, **bold**, "
        "*italic*, - bullets, --- rule)",
    )

    args = parser.parse_args(argv)
    family = "mono" if args.mono else "sans"
    text_opts = dict(family=family, size=args.size, markdown=args.markdown, landscape=args.landscape)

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
        img = format_text(args.text, **text_opts)
    elif args.file:
        try:
            with open(args.file, "r") as f:
                content = f.read()
        except (FileNotFoundError, IsADirectoryError):
            print(f"Error: text file not found: {args.file}", file=sys.stderr)
            sys.exit(1)
        img = format_text(content, **text_opts)
    else:
        # Read from standard input pipe
        if not sys.stdin.isatty():
            img = format_text(sys.stdin.read(), **text_opts)
        else:
            parser.print_help()
            sys.exit(1)

    chunks = encode_raster(img)
    if args.serial:
        send_serial(chunks)
    else:
        send_ble(chunks, rows_per_s=args.rate, verbose=args.verbose)


if __name__ == "__main__":
    main()
