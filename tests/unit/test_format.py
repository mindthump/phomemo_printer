import pytest
from PIL import Image

from phomemo_cli import WIDTH, format_banner, format_image, format_text


@pytest.mark.parametrize("markdown", [False, True])
def test_text_is_label_width_1bit(markdown):
    img = format_text("# Title\n**bold** and *italic*\n- item", markdown=markdown)
    assert img.mode == "1" and img.width == WIDTH and img.height > 0


def test_larger_size_is_taller():
    assert format_text("hello", size="large").height > format_text("hello", size="small").height


def test_banner_is_sideways_label_width():
    img = format_banner("Hi 🎉")
    assert img.mode == "1" and img.width == WIDTH
    assert img.height > format_banner("Hi").height


def test_wide_image_scaled_to_label(tmp_path):
    p = tmp_path / "wide.png"
    Image.linear_gradient("L").resize((800, 400)).save(p)
    img = format_image(str(p))
    assert img.mode == "1" and img.size == (WIDTH, 192)


def test_small_image_bails_by_default(tmp_path):
    p = tmp_path / "small.png"
    Image.new("L", (100, 50), 128).save(p)
    with pytest.raises(SystemExit):
        format_image(str(p))
    assert format_image(str(p), "center").size == (WIDTH, 50)
    assert format_image(str(p), "upscale").size == (WIDTH, 192)
