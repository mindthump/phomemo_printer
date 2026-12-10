# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A command line tool that prints text, banners and images on a Phomemo M02 sticker printer from macOS. The whole tool is one script, `phomemo_cli.py`, run by uv from its PEP 723 header (`#!/usr/bin/env -S uv run --script`; runtime dependencies are listed there, not in a requirements file). It is installed as `phomemo` by symlinking the script into `~/.local/bin`. `README.md` is the user guide; keep it accurate when options, output or error messages change. `m02_ble_probe.py` is a standalone BLE diagnostic with the same header style. `ios/` is a SwiftUI port of the same pipeline (see `ios/README.md`); keep its BLE constants in step with the CLI's.

## Commands

```sh
uv venv .venv && uv pip install -p .venv -r requirements-dev.txt   # pytest + the runtime deps
.venv/bin/python -m pytest                                         # all tests (no printer needed)
./phomemo_cli.py -t "hello"                                        # real print; installed as `phomemo`
```

No linter or build step is configured. Keep the runtime dependency list in the script header and `requirements-dev.txt` in step.

## Architecture

`main(argv=None)` picks one source (`-i`, then `--banner`, `-t`, `-f`, then stdin), renders it to a 384-dot-wide 1-bit PIL image, encodes it, and sends it.

- **Rendering**: `format_text` (word wrap, sizes, optional Markdown subset via `_parse_markdown_blocks`; with `landscape=True` it skips wrapping, keeps only the rows that fit across `WIDTH` via `_fit_across` (warns about the rest), draws on a `WIDTH`-tall canvas and rotates 90° like the banner), `format_banner` (text drawn large on a horizontal canvas, emoji routed by Unicode range to Apple Color Emoji, then rotated 90°), `format_image` (scale, autocontrast, Floyd-Steinberg). Fonts are macOS PostScript names, so rendering only works on macOS.
- **Encoding**: `encode_raster` returns `[ESC @, GS v 0 block..., ESC d 6]`. Blocks are at most `MAX_BLOCK_LINES` rows, and `_RASTER_TABLE` inverts bits and remaps data byte 0x0a to 0x14 (the printer treats 0x0a as a line feed).
- **Transport**: `send_ble` (default) scans with bleak for a name starting `Mr.in_M02`/`M02`, writes to characteristic ff02 in MTU-capped chunks, throttles to an estimated print rate (`BLE_PRINT_ROWS_PER_S`, `BLE_LEAD_ROWS`) because the printer has a small buffer and no flow control, and stays connected until the estimated print time has passed. `send_serial` (`--serial`) uses pyserial on `/dev/cu.Mrin_M02`. The BLE constants were tuned on real hardware; don't change them without a printer to test on.

## Tests

`tests/conftest.py`'s `sent` fixture replaces `send_ble`/`send_serial` and records the chunks, so CLI tests call `phomemo_cli.main([...])` without Bluetooth. Unit tests cover `encode_raster` byte layout and the `format_*` functions (they need the macOS fonts).
