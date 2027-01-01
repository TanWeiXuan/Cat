import pytest
from PIL import Image

from cat_converter import convert_cat
from common import config


def test_conversion_preserves_existing_work(tmp_path, monkeypatch):
    source = config.POSES["sitting"].directory / "cat_sitting_0.png"
    template = config.POSES["standing"].template
    monkeypatch.setattr(config, "BASE_DIR", tmp_path)
    (tmp_path / "cats_2").mkdir()
    out = tmp_path / "cats_2" / "cat_standing_0.png"
    out.write_bytes(b"existing drawing")
    with pytest.raises(FileExistsError, match="--force"):
        convert_cat(source, template)
    assert out.read_bytes() == b"existing drawing"
    assert out == convert_cat(source, template, force=True)
    with Image.open(out) as image, Image.open(template) as original, Image.open(source) as cat:
        body = (0, 600, 2520, 1680)
        face = (1075, 115, 1520, 465)
        assert image.crop(body).tobytes() == original.convert("RGBA").crop(body).tobytes()
        assert image.crop(face).tobytes() == cat.convert("RGBA").crop(face).tobytes()
    with pytest.raises(ValueError, match="input"):
        convert_cat(out, template, force=True)
