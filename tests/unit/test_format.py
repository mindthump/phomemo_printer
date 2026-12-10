import pytest
from PIL import Image

from phomemo_cli import WIDTH, _parse_markdown_blocks, format_banner, format_image, format_text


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


def test_numeric_size_is_honored():
    assert format_text("hello", size=60).height > format_text("hello", size="large").height


def test_landscape_runs_along_the_strip(capsys):
    img = format_text("short\na much, much longer second line", landscape=True)
    assert img.mode == "1" and img.width == WIDTH
    # Strip length follows the longest line; lines are not wrapped.
    assert img.height > format_text("short", landscape=True).height
    assert img.height > format_text("a much, much longer second line").height
    assert capsys.readouterr().err == ""


def test_landscape_drops_lines_that_dont_fit_across(capsys):
    lines = [f"line {n}" for n in range(1, 31)]
    img = format_text("\n".join(lines), size="large", landscape=True)
    assert img.width == WIDTH
    err = capsys.readouterr().err
    assert "don't fit across the label" in err
    assert "'line 30'" not in err  # only the first three dropped lines are quoted
    kept = 30 - int(err.split("Warning: ")[1].split(" ")[0])
    assert 0 < kept < 30
    assert f"'line {kept + 1}'" in err and f"'line {kept}'" not in err


def test_landscape_smaller_size_fits_more_lines(capsys):
    text = "\n".join(f"line {n}" for n in range(1, 13))
    format_text(text, size="small", landscape=True)
    assert capsys.readouterr().err == ""
    format_text(text, size="large", landscape=True)
    assert "dropped" in capsys.readouterr().err


def test_landscape_text_too_big_for_one_line_exits(capsys):
    with pytest.raises(SystemExit):
        format_text("huge", size=360, landscape=True)
    assert "not even one line fits" in capsys.readouterr().err


def test_markdown_heading_levels():
    blocks = _parse_markdown_blocks("# One\n## Two\n### Three\n#### Four\n#tag")
    assert [kind for kind, _ in blocks] == ["h1", "h2", "h3", "h3", "para"]
    assert blocks[2][1] == [("Three", False, False)]
