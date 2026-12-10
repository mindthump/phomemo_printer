import pytest
from PIL import Image

from phomemo_cli import main


def test_text_goes_over_ble_by_default(sent):
    main(["-t", "hello"])
    assert len(sent) == 1 and sent[0][0] == "ble"
    assert sent[0][1][0] == b"\x1b\x40"


def test_serial_flag(sent):
    main(["--serial", "--banner", "hi"])
    assert sent[0][0] == "serial"


def test_text_file_and_image(sent, tmp_path):
    txt = tmp_path / "note.txt"
    txt.write_text("from a file")
    img = tmp_path / "pic.png"
    Image.new("L", (500, 100), 128).save(img)
    main(["-f", str(txt)])
    main(["-i", str(img)])
    assert len(sent) == 2


@pytest.mark.parametrize("flag", ["-f", "-i"])
def test_missing_file_exits_without_printing(sent, tmp_path, flag, capsys):
    with pytest.raises(SystemExit) as e:
        main([flag, str(tmp_path / "nope")])
    assert e.value.code == 1 and not sent
    assert "not found" in capsys.readouterr().err


def test_landscape_flag_prints_sideways(sent):
    main(["--landscape", "--size", "40", "-t", "first line\nsecond line"])
    assert len(sent) == 1


@pytest.mark.parametrize("size", ["huge", "3", "1000"])
def test_bad_size_is_a_usage_error(sent, size):
    with pytest.raises(SystemExit) as e:
        main(["--size", size, "-t", "hi"])
    assert e.value.code == 2 and not sent
