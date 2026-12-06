from PIL import Image

from phomemo_cli import MAX_BLOCK_LINES, WIDTH, encode_raster

ROW = WIDTH // 8


def blank(height, color=1):
    return Image.new("1", (WIDTH, height), color)


def test_framing_and_single_block():
    chunks = encode_raster(blank(10))
    assert chunks[0] == b"\x1b\x40"
    assert chunks[-1] == b"\x1b\x64\x06"
    block = chunks[1]
    assert block[:8] == b"\x1d\x76\x30\x00" + bytes([ROW, 0, 10, 0])
    assert len(block) == 8 + 10 * ROW


def test_white_prints_nothing_black_prints_everything():
    assert set(encode_raster(blank(1, 1))[1][8:]) == {0}
    assert set(encode_raster(blank(1, 0))[1][8:]) == {0xFF}


def test_long_image_splits_into_blocks():
    height = MAX_BLOCK_LINES * 2 + 5
    blocks = encode_raster(blank(height))[1:-1]
    assert [b[6] | b[7] << 8 for b in blocks] == [MAX_BLOCK_LINES, MAX_BLOCK_LINES, 5]
    assert sum(len(b) - 8 for b in blocks) == height * ROW


def test_line_feed_byte_never_sent_as_data():
    # PIL byte 0xF5 inverts to 0x0A, which the printer would read as a line feed.
    img = Image.frombytes("1", (WIDTH, 1), bytes([0xF5]) * ROW)
    data = encode_raster(img)[1][8:]
    assert 0x0A not in data and set(data) == {0x14}
