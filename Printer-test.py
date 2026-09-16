import serial
from PIL import Image, ImageDraw, ImageFont

PORT = "/dev/tty.Mrin_M02"
BAUD = 115200  # Virtual Bluetooth serial baud rate is ignored by RFCOMM, but required by driver


def create_sample_image(text: str) -> Image.Image:
    # 384 pixels wide required for M02 (203 DPI @ 48mm active width)
    width = 384
    font_size = 24

    # Simple line canvas
    img = Image.new("1", (width, 100), color=1)  # 1-bit mode, white background
    draw = ImageDraw.Draw(img)

    try:
        font = ImageFont.truetype("Helvetica", font_size)
    except IOError:
        font = ImageFont.load_default()

    draw.text((10, 30), text, fill=0, font=font)
    return img


def image_to_phomemo_bytes(img: Image.Image) -> bytearray:
    # Ensure image dimensions match expected constraints
    width, height = img.size
    bytes_per_row = width // 8

    buf = bytearray()

    # ESC/POS Initialize
    buf.extend(b"\x1b\x40")

    # GS v 0 Raster command header:
    # 0x1d 0x76 0x30 0x00 [xL] [xH] [yL] [yH]
    xL = bytes_per_row & 0xFF
    xH = (bytes_per_row >> 8) & 0xFF
    yL = height & 0xFF
    yH = (height >> 8) & 0xFF

    buf.extend(b"\x1d\x76\x30\x00")
    buf.extend(bytes([xL, xH, yL, yH]))

    # Raster pixel bytes (0 = white, 1 = black inverted for ESC/POS)
    for y in range(height):
        for x_byte in range(bytes_per_row):
            byte_val = 0
            for bit in range(8):
                pixel = img.getpixel((x_byte * 8 + bit, y))
                if pixel == 0:  # Black pixel
                    byte_val |= (1 << (7 - bit))
            buf.append(byte_val)

    # Feed paper (ESC d <lines>)
    buf.extend(b"\x1b\x64\x04")
    return buf


def main():
    print(f"Generating test image...")
    img = create_sample_image("M02 Direct Serial Test")
    payload = image_to_phomemo_bytes(img)

    print(f"Opening serial connection to {PORT}...")
    try:
        with serial.Serial(PORT, BAUD, timeout=5) as ser:
            ser.write(payload)
            ser.flush()
        print("Print payload successfully sent!")
    except Exception as e:
        print(f"Error opening or writing to serial port: {e}")


if __name__ == "__main__":
    main()