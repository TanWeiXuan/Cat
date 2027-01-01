import pytest
from PIL import Image

from cat_to_ascii import image_to_ascii, main, render


def test_brightness():
    assert image_to_ascii(Image.new("L", (2, 2), 255)) == "@@\n@@"
    assert image_to_ascii(Image.new("L", (2, 1), 0)) == "  "


@pytest.mark.parametrize("filename", ["cat_sitting_$_$.png", "cat_standing_0.png"])
def test_bounded_render(filename):
    lines = render([filename, "--mw", "80", "--mh", "25"]).splitlines()
    assert len(lines) == 25
    assert 1 <= len(lines[0]) <= 80
    assert len(render([filename, "--mw", "1"])) == 1


@pytest.mark.parametrize(
    "args",
    [
        ["../cat_sitting_0.png"],
        ["cat_sitting_0.png", "--mw", "0"],
        ["cat_sitting_0.png", "--mh", "251"],
        ["missing.png"],
    ],
)
def test_invalid_command(args):
    with pytest.raises(SystemExit):
        render(args)


def test_discussion(monkeypatch, capsys):
    monkeypatch.setenv("ASCII_CAT_COMMENT", "/ascii-cat cat_sitting_0.png --mw 20")
    main()
    assert capsys.readouterr().out.startswith("```\n")
