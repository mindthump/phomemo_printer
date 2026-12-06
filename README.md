# Phomemo M02 printer

Prints text, banners and pictures on a Phomemo M02 mini sticker printer from the command line, on a Mac, over Bluetooth.

- **Text** wraps to the label width, in sans or monospace, in three sizes, with optional simple Markdown.
- **Banners** print a short phrase sideways in huge letters, as long a strip as it needs. Emoji work.
- **Pictures** are scaled to the label and dithered to black and white.

The printer is found over Bluetooth LE automatically: no pairing and no port to set up.

There is also an iPhone app with the same text, banner and picture modes in [`ios/`](ios/README.md).

## What you need

- macOS (fonts are looked up by their macOS names: Arial, Courier New, Apple Color Emoji).
- [uv](https://docs.astral.sh/uv/). The script declares its own Python version and packages (bleak, Pillow, pyserial) at the top, and uv fetches them the first time it runs, then reuses its cache.
- The first time, macOS asks whether your terminal may use Bluetooth. Say yes.

## Install

Put a `phomemo` command on your PATH by linking to the script (it's already executable):

```sh
ln -s ~/repos/phomemo_printer/phomemo_cli.py ~/.local/bin/phomemo
```

Use the path where you keep the repository, and any folder on your PATH in place of `~/.local/bin`. Changes to the repository take effect right away. If you move the repository, make the link again.

## Quick start

Turn the printer on, then:

```sh
phomemo -t "Hello there"              # a line of text
phomemo --banner "HAPPY BIRTHDAY 🎂"  # big sideways banner
phomemo -i ~/Pictures/cat.jpg         # a picture
phomemo -i hang.jpg --small-image upscale  # test picture in this repo: the Hanged Man tarot card (Rider-Waite, 1909, public domain)
phomemo -f shopping.txt               # the contents of a text file
pbpaste | phomemo                     # anything piped in
```

It scans for the printer (up to 10 seconds), sends the job, and waits until the printer should have finished before it lets go of the connection. Disconnecting too early makes the printer drop the end of the job.

## Options

| Option | What it does |
|---|---|
| `-t TEXT` | print this text |
| `-f FILE` | print the text in this file |
| `--banner TEXT` | print a short phrase sideways, filling the label width. Line breaks and runs of spaces become single spaces. |
| `-i IMAGE` | print a picture (PNG, JPG, anything Pillow opens) |
| `--size small\|medium\|large` | text size (default `medium`) |
| `--mono` | monospace font instead of sans-serif (text and banners) |
| `-m`, `--markdown` | read the text as simple Markdown (see below) |
| `--small-image bail\|center\|upscale` | what to do with a picture that is already narrower than the label (384 dots). The default, `bail`, stops with a warning; `center` prints it at its own size; `upscale` stretches it to fill the width. |
| `--serial` | send over the Classic Bluetooth serial port `/dev/cu.Mrin_M02` instead of Bluetooth LE. The printer must be paired in System Settings. |
| `--rate N` | Bluetooth LE: assumed print speed in rows a second (default 80). Lower it if long prints lose their start; raise it if prints feel slow. |
| `-v`, `--verbose` | Bluetooth LE: show every status message from the printer |

Only one of `-t`, `-f`, `--banner` and `-i` is used; if you give several, `-i` wins, then `--banner`, `-t`, `-f`. With none of them, text is read from a pipe.

### Markdown

With `-m`, each line can be:

- `# Heading` or `## Smaller heading`
- `- item` or `* item` for a bullet
- `---` for a horizontal rule

and inside any line, `**bold**` and `*italic*`.

## Diagnostics

`m02_ble_probe.py` talks to the printer directly, for when something isn't working:

```sh
uv run m02_ble_probe.py --scan    # list nearby Bluetooth LE devices and the M02's services
uv run m02_ble_probe.py --test    # print a small test pattern
uv run m02_ble_probe.py --raw payload.bin   # send a ready-made ESC/POS payload
```

`--chunk` and `--pace-ms` change the write size and the delay between writes.

## When something goes wrong

- **"M02 not found over BLE"**: the printer is off, out of range, or connected to something else. A printer that is connected over Classic Bluetooth (the serial port is open, or the Phomemo app has it) stops advertising over LE. Close the other connection, or use `--serial`.
- **"timed out talking to the printer"**: it went out of range or turned off mid-job. Run again.
- **The end of a long print is missing, or a long banner loses its beginning**: the data got ahead of the printhead. Try `--rate 60`.
- **"small image"**: the picture is narrower than the label. Pick `--small-image center` or `upscale`.
- **"dithers to N% black"**: the picture is very dark and will likely print as a muddy block. Use a lighter or higher-contrast one.
- **Serial: "timed out connecting to /dev/cu.Mrin_M02"**: the printer isn't paired, isn't on, or the port name differs (`ls /dev/cu.*`).

## Credits

This work was inspired by, and began from, Heather Ward's [hkeward/phomemo_printer](https://github.com/hkeward/phomemo_printer), which showed how to drive the M02 from Python. Thank you! It remains GPL-2.0 licensed (see `LICENSE`). The raster block size and the line-feed byte workaround follow [vivier/phomemo-tools](https://github.com/vivier/phomemo-tools).
