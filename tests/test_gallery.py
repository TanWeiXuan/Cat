import json
from pathlib import Path
from urllib.parse import quote

import pytest
from generate_gallery import END_MARKER, START_MARKER, update_gallery
from PIL import Image

BEFORE = b"# Cats\r\n\r\nText before the gallery.\r\n\r\n" + START_MARKER + b"\r\n"
AFTER = END_MARKER + b"\r\n\r\n## Text after the gallery\r\nLeave this intact."


def write_cat(path: Path, color: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (600, 400), color).save(path)


def snapshot(root: Path) -> dict[Path, tuple[bytes, int]]:
    return {
        path.relative_to(root): (path.read_bytes(), path.stat().st_mtime_ns)
        for path in root.rglob("*")
        if path.is_file()
    }


def test_update_rebuilds_the_gallery_and_updates_changed_previews(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    readme = tmp_path / "README.md"
    readme.write_bytes(BEFORE + b"Outdated gallery.\r\n" + AFTER)
    sitting = "cats/cat_sitting_otter.png"
    standing = "cats_2/cat_standing_^_^.png"
    sitting_preview = "scripts/misc/jpeg_cats/cat_sitting_otter.jpg"
    standing_preview = "scripts/misc/jpeg_cats_2/cat_standing_^_^.jpg"
    write_cat(tmp_path / sitting, "blue")
    write_cat(tmp_path / standing, "green")
    orphan = tmp_path / "scripts/misc/jpeg_cats/cat_sitting_orphan.jpg"
    orphan.parent.mkdir(parents=True)
    orphan.write_bytes(b"orphan")
    unrelated = orphan.with_name("unrelated.jpg")
    unrelated.write_bytes(b"unrelated")

    update_gallery(tmp_path)

    markdown = readme.read_bytes()
    assert markdown.startswith(BEFORE)
    assert markdown.endswith(AFTER)
    assert b"\n" not in markdown.replace(b"\r\n", b"")
    assert b"2 cats and counting." in markdown
    assert b"<details" not in markdown
    assert b"#### Sitting Cat gallery (1)" in markdown
    assert b"#### Standing Cat gallery (1)" in markdown
    assert b"|:---:|" in markdown
    assert b'alt="Sitting cat, otter"' in markdown
    assert b'alt="Standing cat, ^_^"' in markdown
    for image, preview in [(sitting, sitting_preview), (standing, standing_preview)]:
        assert f"]({quote(image)})".encode() in markdown
        assert f'src="{quote(preview)}"'.encode() in markdown
        with Image.open(tmp_path / preview) as thumb:
            assert thumb.size == (400, 267)
    assert not orphan.exists()
    assert unrelated.read_bytes() == b"unrelated"
    assert json.loads((tmp_path / "cats.json").read_bytes()) == [
        {"pose": "sitting", "name": "otter", "image": sitting, "thumbnail": sitting_preview},
        {"pose": "standing", "name": "^_^", "image": standing, "thumbnail": standing_preview},
    ]

    first_run = snapshot(tmp_path)
    with monkeypatch.context() as patch:

        def unexpected_resize(*args: object, **kwargs: object) -> None:
            pytest.fail("Rebuilding an unchanged gallery should reuse its previews")

        patch.setattr(Image.Image, "thumbnail", unexpected_resize)
        update_gallery(tmp_path)
    assert first_run == snapshot(tmp_path)

    write_cat(tmp_path / sitting, "red")
    update_gallery(tmp_path)
    after_change = snapshot(tmp_path)
    assert after_change[Path(sitting_preview)][0] != first_run[Path(sitting_preview)][0]
    assert after_change[Path(standing_preview)] == first_run[Path(standing_preview)]
    assert after_change[Path("README.md")] == first_run[Path("README.md")]
    assert after_change[Path("cats.json")] == first_run[Path("cats.json")]

    (tmp_path / standing_preview).write_bytes(b"damaged JPEG")
    update_gallery(tmp_path)
    assert (tmp_path / standing_preview).read_bytes() == after_change[Path(standing_preview)][0]


@pytest.mark.parametrize(
    "markdown",
    [
        b"# Cats\n" + END_MARKER,
        b"# Cats\n" + START_MARKER,
        BEFORE + START_MARKER + b"\r\n" + AFTER,
        BEFORE + AFTER + b"\r\n" + END_MARKER,
        END_MARKER + b"\n" + START_MARKER,
    ],
    ids=["missing-start", "missing-end", "duplicate-start", "duplicate-end", "reversed"],
)
def test_invalid_markers_leave_generated_files_untouched(tmp_path: Path, markdown: bytes) -> None:
    (tmp_path / "README.md").write_bytes(markdown)
    write_cat(tmp_path / "cats" / "cat_sitting_otter.png", "blue")
    before = snapshot(tmp_path)

    with pytest.raises(ValueError, match="gallery marker"):
        update_gallery(tmp_path)

    assert snapshot(tmp_path) == before
