import asyncio
import json
from types import SimpleNamespace

import cat_telegram_sticker_maker as stickers
import pytest
from common.config import POSES
from telegram.error import BadRequest, RetryAfter, TimedOut

POSE = POSES["sitting"]
PACK = "Sitting_Cats_by_CatStickerMaker_bot"
FROG = "cat_sitting_frog.png"
FOX = "cat_sitting_fox.png"
OLD = "cat_sitting_old.png"


def remote_sticker(identity):
    return SimpleNamespace(file_id=f"file-{identity}", file_unique_id=identity)


class FakeBot:
    def __init__(self, identities=None):
        self.pack = None if identities is None else [remote_sticker(i) for i in identities]
        self.writes = []
        self.upload_errors = []
        self.add_timed_out = False
        self.delete_errors = []

    async def get_me(self):
        return SimpleNamespace(username="CatStickerMaker_bot")

    async def get_sticker_set(self, name):
        assert name == PACK
        if self.pack is None:
            raise BadRequest("STICKERSET_INVALID")
        return SimpleNamespace(name=name, sticker_type="regular", stickers=self.pack)

    async def upload_sticker_file(self, user_id, sticker, sticker_format):
        assert user_id == 123 and sticker_format == "static"
        self.writes.append(("upload", sticker.filename))
        if self.upload_errors:
            raise self.upload_errors.pop(0)
        return remote_sticker(sticker.filename.removesuffix(".png"))

    async def create_new_sticker_set(self, user_id, name, title, stickers):
        self.writes.append(("create", name))
        assert self.pack is None and len(stickers) == 1
        self.pack = [remote_sticker(stickers[0].sticker.removeprefix("file-"))]

    async def add_sticker_to_set(self, user_id, name, sticker):
        self.writes.append(("add", sticker.sticker))
        self.pack.append(remote_sticker(sticker.sticker.removeprefix("file-")))
        if self.add_timed_out:
            raise TimedOut()

    async def set_sticker_position_in_set(self, file_id, position):
        self.writes.append(("move", file_id))
        old_position = next(i for i, sticker in enumerate(self.pack) if sticker.file_id == file_id)
        self.pack.insert(position, self.pack.pop(old_position))

    async def delete_sticker_from_set(self, file_id):
        self.writes.append(("delete", file_id))
        if self.delete_errors:
            raise self.delete_errors.pop(0)
        self.pack = [sticker for sticker in self.pack if sticker.file_id != file_id]

    def identities(self):
        return [sticker.file_unique_id for sticker in self.pack]


def artwork(filename, digest="a"):
    return stickers.Artwork(filename, "cat", b"mock-png", digest * 64)


def save_state(path, records, preserve=()):
    path.write_text(
        json.dumps(
            {
                "version": 1,
                "packs": {
                    PACK: {
                        "stickers": {
                            name: {"file_unique_id": identity, "sha256": hash_value}
                            for name, (identity, hash_value) in records.items()
                        },
                        "preserve": list(preserve),
                    }
                },
            }
        ),
        encoding="utf-8",
    )


def sync(bot, path, images, **options):
    return asyncio.run(
        stickers.synchronize(
            bot,
            stickers.StateFile(path),
            [POSE],
            {"sitting": {image.filename: image for image in images}},
            **options,
        )
    )


def test_empty_input_is_rejected(monkeypatch, tmp_path):
    from PIL import Image

    template = tmp_path / "template.png"
    Image.new("RGB", (2520, 1680)).save(template)
    directory = tmp_path / "cats"
    directory.mkdir()
    monkeypatch.setattr(type(POSE), "template", property(lambda pose: template))
    monkeypatch.setattr(type(POSE), "directory", property(lambda pose: directory))

    with pytest.raises(stickers.SyncError, match="no PNGs"):
        stickers.preflight([POSE])


def test_dry_run_and_publish_unchanged_set(tmp_path, capsys):
    path = tmp_path / "state.json"
    save_state(path, {FROG: ("existing", "a" * 64)})
    bot = FakeBot(["existing"])
    before = path.read_bytes()
    assert sync(bot, path, [artwork(FROG), artwork(FOX)]) == 0
    assert sync(bot, path, [artwork(FROG)], user_id=123) == 0
    assert bot.writes == []
    assert path.read_bytes() == before
    output = capsys.readouterr().out
    assert "unchanged" in output and "add" in output


def test_migration_requires_review_and_only_adopts_explicit_mapping(tmp_path):
    path = tmp_path / "state.json"
    bot = FakeBot(["existing", "manual"])
    assert sync(bot, path, [artwork(FROG)], user_id=123, allow_removals=True) == 1
    assert bot.writes == []
    assert not path.exists()

    save_state(path, {FROG: ("existing", None)}, preserve=["manual"])
    assert sync(bot, path, [artwork(FROG)], user_id=123) == 0
    assert bot.writes == []
    assert bot.identities() == ["existing", "manual"]
    assert stickers.load_state(path)[PACK].stickers[FROG].sha256 == "a" * 64


def test_add_preserves_existing_stickers_and_is_incremental(tmp_path):
    path = tmp_path / "state.json"
    save_state(path, {FROG: ("existing", "a" * 64)})
    bot = FakeBot(["existing"])
    bot.add_timed_out = True
    assert sync(bot, path, [artwork(FROG), artwork(FOX)], user_id=123) == 0
    assert bot.writes == [("upload", FOX), ("add", "file-cat_sitting_fox")]
    assert bot.identities() == ["existing", "cat_sitting_fox"]
    bot.writes.clear()
    assert sync(bot, path, [artwork(FROG), artwork(FOX)], user_id=123) == 0
    assert bot.writes == []


def test_failed_upload_keeps_old_and_skips_removal_then_can_retry(tmp_path, capsys):
    path = tmp_path / "state.json"
    save_state(path, {FROG: ("existing", "b" * 64), OLD: ("orphan", "a" * 64)})
    bot = FakeBot(["existing", "orphan"])
    bot.upload_errors = [BadRequest("bad upload")]
    assert sync(bot, path, [artwork(FROG)], user_id=123, allow_removals=True) == 1
    assert bot.identities() == ["existing", "orphan"]
    assert bot.writes == [("upload", FROG)]
    assert "0/2 planned changes completed" in capsys.readouterr().out

    bot.upload_errors = [RetryAfter(0)]
    bot.writes.clear()
    assert sync(bot, path, [artwork(FROG)], user_id=123) == 0
    assert bot.writes == [
        ("upload", FROG),
        ("upload", FROG),
        ("add", "file-cat_sitting_frog"),
        ("move", "file-cat_sitting_frog"),
        ("delete", "file-existing"),
    ]
    assert bot.identities() == ["cat_sitting_frog", "orphan"]


def test_replacement_resumes_when_deletion_fails(tmp_path):
    path = tmp_path / "state.json"
    save_state(path, {FROG: ("existing", "b" * 64), FOX: ("other", "a" * 64)})
    bot = FakeBot(["existing", "other"])
    bot.delete_errors = [BadRequest("cannot delete")]
    assert sync(bot, path, [artwork(FROG), artwork(FOX)], user_id=123) == 1
    assert bot.identities() == ["cat_sitting_frog", "existing", "other"]
    assert stickers.load_state(path)[PACK].pending.filename == FROG

    bot.writes.clear()
    assert sync(bot, path, [artwork(FROG), artwork(FOX)], user_id=123) == 0
    assert bot.identities() == ["cat_sitting_frog", "other"]
    assert bot.writes == [("delete", "file-existing")]
    assert stickers.load_state(path)[PACK].pending is None


def test_create_and_explicitly_remove_managed_sticker(tmp_path):
    path = tmp_path / "state.json"
    bot = FakeBot()
    assert sync(bot, path, [artwork(FROG), artwork(OLD)], user_id=123) == 0
    assert [kind for kind, item in bot.writes] == ["upload", "create", "upload", "add"]
    bot.writes.clear()
    assert sync(bot, path, [artwork(FROG)], user_id=123) == 0
    assert bot.writes == []
    assert sync(bot, path, [artwork(FROG)], user_id=123, allow_removals=True) == 0
    assert bot.writes == [("delete", "file-cat_sitting_old")]
    assert OLD not in stickers.load_state(path)[PACK].stickers


def test_inventory_suggests_only_unambiguous_matches(tmp_path):
    import io
    from unittest.mock import AsyncMock

    from PIL import Image

    bot = FakeBot(["first", "second", "third"])
    for sticker in bot.pack:
        sticker.is_animated = sticker.is_video = False
    pictures = [Image.new("RGBA", (10, 10), color) for color in ("black", "white")]
    images = []
    for image, filename in zip(pictures, (FROG, FOX), strict=True):
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        images.append(
            stickers.Artwork(filename, "example", buffer.getvalue(), stickers.pixel_digest(image))
        )
    bot.get_file = AsyncMock(
        side_effect=[
            SimpleNamespace(download_as_bytearray=AsyncMock(return_value=image.png))
            for image in (images[0], images[1], images[1])
        ]
    )
    directory = tmp_path / "inventory"
    asyncio.run(
        stickers.inspect_packs(bot, [POSE], {POSE.name: {a.filename: a for a in images}}, directory)
    )
    assert bot.writes == []
    mapping = stickers.load_state(directory / "sticker-state.draft.json")[PACK]
    assert mapping.stickers == {FROG: stickers.Entry("first", None)}
    assert len(list(directory.glob("*.png"))) == 3
