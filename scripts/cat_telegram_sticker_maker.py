"""Plan and publish incremental updates to the two Cat sticker packs."""

import argparse
import asyncio
import csv
import hashlib
import io
import json
import os
import re
import sys
import tempfile
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import timedelta
from functools import partial
from pathlib import Path

from common.config import BACKGROUND_RGBA, POSES, Pose
from common.image_utils import color_mask
from common.validation import cat_name
from PIL import Image
from telegram import Bot, InputFile, InputSticker, Sticker
from telegram.error import BadRequest, NetworkError, RetryAfter, TelegramError

MAX_STICKERS = 120
MAX_STICKER_BYTES = 512 * 1024
ATTEMPTS = 3


class SyncError(Exception):
    """An operation could not be safely planned or verified."""


@dataclass(frozen=True)
class Artwork:
    filename: str
    keyword: str
    png: bytes
    sha256: str


@dataclass(frozen=True)
class Entry:
    file_unique_id: str
    sha256: str | None


@dataclass(frozen=True)
class Pending:
    filename: str
    file_unique_id: str
    sha256: str
    upload_file_id: str


@dataclass
class PackState:
    stickers: dict[str, Entry] = field(default_factory=dict)
    preserve: list[str] = field(default_factory=list)
    pending: Pending | None = None


@dataclass(frozen=True)
class Change:
    action: str
    filename: str


@dataclass(frozen=True)
class Plan:
    name: str
    title: str
    artwork: dict[str, Artwork]
    changes: list[Change]


def pixel_digest(image: Image.Image) -> str:
    invisible = image.getchannel("A").point(lambda alpha: 255 if alpha == 0 else 0)
    normalized = image.copy()
    normalized.paste((0, 0, 0, 0), mask=invisible)
    pixels = f"{image.width}x{image.height}:".encode() + normalized.tobytes()
    return hashlib.sha256(pixels).hexdigest()


def prepare(path: Path, pose: Pose, expected_size: tuple[int, int]) -> Artwork:
    keyword = cat_name(path, pose)
    if len(keyword) > 64:
        raise ValueError("sticker keyword exceeds 64 characters")
    with Image.open(path) as source:
        if source.format != "PNG" or source.size != expected_size or source.n_frames != 1:
            raise ValueError(f"expected a single-frame PNG measuring {expected_size}")
        source.verify()
    with Image.open(path) as source:
        image = source.crop(pose.roi).convert("RGBA")

    background = color_mask(image.split()[:3], BACKGROUND_RGBA[:3])
    image.paste((255, 255, 255, 0), mask=background)
    image.thumbnail((512, 512), Image.Resampling.LANCZOS)
    if max(image.size) != 512 or image.getchannel("A").getbbox() is None:
        raise ValueError("sticker must have visible artwork and an edge of exactly 512 pixels")

    output = io.BytesIO()
    image.save(output, format="PNG", optimize=True)
    png = output.getvalue()
    if len(png) > MAX_STICKER_BYTES:
        raise ValueError(f"rendered PNG exceeds {MAX_STICKER_BYTES} bytes")
    return Artwork(path.name, keyword, png, pixel_digest(image))


def preflight(poses: list[Pose]) -> dict[str, dict[str, Artwork]]:
    artwork_by_pose = {}
    errors = []
    for pose in poses:
        try:
            with Image.open(pose.template) as template:
                expected_size = template.size
            left, top, right, bottom = pose.roi
            if not (
                0 <= left < right <= expected_size[0] and 0 <= top < bottom <= expected_size[1]
            ):
                raise ValueError("crop is outside the template")
            paths = sorted(
                path for path in pose.directory.iterdir() if path.suffix.lower() == ".png"
            )
        except (OSError, ValueError) as error:
            errors.append(f"{pose.name}: {error}")
            continue
        if not paths:
            errors.append(f"{pose.name}: no PNGs found in {pose.directory}")
        if len(paths) > MAX_STICKERS:
            errors.append(
                f"{pose.name}: {len(paths)} PNGs exceeds the pack limit of {MAX_STICKERS}"
            )
        artwork = {}
        for path in paths:
            try:
                artwork[path.name] = prepare(path, pose, expected_size)
            except (OSError, SyntaxError, ValueError, Image.DecompressionBombError) as error:
                errors.append(f"{path.name!r}: {error}")
        artwork_by_pose[pose.name] = artwork
    if errors:
        raise SyncError("local preflight failed:\n  " + "\n  ".join(errors))
    return artwork_by_pose


def valid_id(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_-]+", value) is not None


def valid_digest(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def load_state(path: Path) -> dict[str, PackState]:
    if not path.exists():
        return {}
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
        if document["version"] != 1:
            raise ValueError("expected state format version 1")
        states = {}
        for name, pack in document["packs"].items():
            prefix = next(
                (
                    pose.prefix
                    for pose in POSES.values()
                    if name.startswith(pose.sticker_title.replace(" ", "_") + "_by_")
                ),
                "",
            )
            if not prefix or not valid_id(name):
                raise ValueError(f"invalid pack name {name!r}")
            stickers = {filename: Entry(**entry) for filename, entry in pack["stickers"].items()}
            preserve = pack.get("preserve", [])
            raw_pending = pack.get("pending")
            pending = Pending(**raw_pending) if raw_pending is not None else None
            ids = [entry.file_unique_id for entry in stickers.values()]
            ids_json = ids + preserve
            if not all(valid_id(value) for value in ids_json) or len(set(ids_json)) != len(
                ids_json
            ):
                raise ValueError(f"invalid or repeated sticker ID in {name}")
            filenames = list(stickers)
            if pending is not None:
                filenames.append(pending.filename)
                if (
                    not valid_id(pending.file_unique_id)
                    or not valid_id(pending.upload_file_id)
                    or not valid_digest(pending.sha256)
                    or pending.file_unique_id in ids_json
                ):
                    raise ValueError(f"invalid pending sticker in {name}")
            for filename in filenames:
                if Path(filename).name != filename or not filename.startswith(prefix):
                    raise ValueError(f"invalid filename {filename!r} in {name}")
            for entry in stickers.values():
                if entry.sha256 is not None and not valid_digest(entry.sha256):
                    raise ValueError(f"invalid artwork hash in {name}")
            states[name] = PackState(stickers, preserve, pending)
        return states
    except (AttributeError, KeyError, OSError, TypeError, ValueError) as error:
        raise SyncError(f"could not read sticker state {path}: {error}") from None


class StateFile:
    def __init__(self, path: Path):
        self.path = path
        self.packs = load_state(path)

    def save(self) -> None:
        document = {
            "version": 1,
            "packs": {name: asdict(pack) for name, pack in self.packs.items()},
        }
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=self.path.parent, delete=False
        ) as temporary:
            filename = Path(temporary.name)
            try:
                json.dump(document, temporary, indent=2, sort_keys=True)
                temporary.write("\n")
                temporary.flush()
                os.fsync(temporary.fileno())
                temporary.close()
                filename.replace(self.path)
            finally:
                filename.unlink(missing_ok=True)


@contextmanager
def publish_lock(path: Path):
    lock = path.with_name(path.name + ".lock")
    try:
        lock.touch(exist_ok=False)
    except FileExistsError:
        raise SyncError(f"publish lock already exists at {lock}") from None
    try:
        yield
    finally:
        lock.unlink()


async def retry(operation):
    for attempt in range(ATTEMPTS):
        try:
            return await operation()
        except BadRequest:
            raise
        except RetryAfter as error:
            wait = error.retry_after
            delay = wait.total_seconds() if isinstance(wait, timedelta) else wait
            if attempt == ATTEMPTS - 1 or delay > 60:
                raise
        except NetworkError:
            if attempt == ATTEMPTS - 1:
                raise
            delay = 2**attempt
        await asyncio.sleep(delay)


async def fetch_pack(bot: Bot, name: str) -> list[Sticker] | None:
    try:
        sticker_set = await retry(lambda: bot.get_sticker_set(name))
    except BadRequest as error:
        if str(error).casefold().replace(" ", "_") == "stickerset_invalid":
            return None
        raise
    if sticker_set.sticker_type != "regular" or sticker_set.name.casefold() != name.casefold():
        raise SyncError(f"{name}: unexpected Telegram pack name or type")
    return list(sticker_set.stickers)


def pack_name(pose: Pose, username: str) -> str:
    name = f"{pose.sticker_title.replace(' ', '_')}_by_{username}"
    if len(name) > 64 or "__" in name or not valid_id(name):
        raise SyncError(f"invalid Telegram sticker set name {name!r}")
    return name


async def inspect_packs(bot, poses, artwork_by_pose, output: Path) -> None:
    username = (await retry(bot.get_me)).username
    if not username:
        raise SyncError("Telegram did not return a bot username")
    output.mkdir()
    draft = StateFile(output / "sticker-state.draft.json")
    with (output / "inventory.csv").open("w", newline="", encoding="utf-8") as inventory:
        writer = csv.writer(inventory)
        writer.writerow(["pack", "position", "file_unique_id", "preview", "exact_matches"])
        for pose in poses:
            name = pack_name(pose, username)
            remote = await fetch_pack(bot, name) or []
            local = artwork_by_pose[pose.name]
            proposed = PackState()
            draft.packs[name] = proposed
            ambiguous = set()
            for position, sticker in enumerate(remote, start=1):
                preview, matches = "", ""
                if not (sticker.is_animated or sticker.is_video):
                    file = await retry(lambda: bot.get_file(sticker.file_id))
                    data = await retry(file.download_as_bytearray)
                    with Image.open(io.BytesIO(data)) as source:
                        image = source.convert("RGBA")
                    digest = pixel_digest(image)
                    matches = " | ".join(
                        item.filename for item in local.values() if item.sha256 == digest
                    )
                    if matches in local and matches not in ambiguous:
                        # Do not guess when more than one live sticker matches the same file.
                        if matches in proposed.stickers:
                            del proposed.stickers[matches]
                            ambiguous.add(matches)
                        else:
                            proposed.stickers[matches] = Entry(sticker.file_unique_id, None)
                    preview = f"{pose.name}-{position:03}.png"
                    image.thumbnail((128, 128), Image.Resampling.LANCZOS)
                    image.save(output / preview)
                writer.writerow([name, position, sticker.file_unique_id, preview, matches])
    draft.save()
    print(f"Sticker inventory saved to {output / 'inventory.csv'}.")


def pack_index(remote: list[Sticker]) -> dict[str, Sticker]:
    indexed = {sticker.file_unique_id: sticker for sticker in remote}
    if len(indexed) != len(remote):
        raise SyncError("remote pack has repeated sticker file IDs")
    return indexed


def check_unmanaged(remote: list[Sticker], state: PackState) -> None:
    known_ids = {entry.file_unique_id for entry in state.stickers.values()} | set(state.preserve)
    if state.pending:
        known_ids.add(state.pending.file_unique_id)
    unknown = [
        f"#{position} {sticker.file_unique_id}"
        for position, sticker in enumerate(remote, start=1)
        if sticker.file_unique_id not in known_ids
    ]
    if unknown:
        raise SyncError("review unmanaged stickers: " + ", ".join(unknown))


def make_plan(
    name: str,
    title: str,
    artwork: dict[str, Artwork],
    state: PackState,
    remote: list[Sticker] | None,
    allow_removals: bool,
) -> Plan:
    indexed = pack_index(remote or [])
    pending = state.pending
    check_unmanaged(remote or [], state)

    changes = []
    if pending:
        if pending.filename not in artwork or artwork[pending.filename].sha256 != pending.sha256:
            raise SyncError(f"{name}: pending {pending.filename} requires the original artwork")
        previous = state.stickers.get(pending.filename)
        if (
            previous
            and previous.file_unique_id not in indexed
            and pending.file_unique_id not in indexed
        ):
            raise SyncError(f"{name}: both versions of pending {pending.filename} are missing")
        changes.append(Change("resume", pending.filename))

    for filename, local in artwork.items():
        if pending and filename == pending.filename:
            continue
        entry = state.stickers.get(filename)
        if entry is None:
            action = "add"
        elif entry.file_unique_id not in indexed:
            raise SyncError(f"{name}: managed sticker is missing from the live pack: {filename}")
        elif entry.sha256 is None:
            action = "adopt"
        elif entry.sha256 == local.sha256:
            action = "unchanged"
        else:
            action = "replace"
        changes.append(Change(action, filename))

    for filename, entry in state.stickers.items():
        if filename in artwork:
            continue
        if entry.sha256 is None:
            raise SyncError(f"{name}: adoption requires a local PNG: {filename}")
        if entry.file_unique_id not in indexed:
            action = "forget"
        elif not allow_removals:
            action = "keep"
        else:
            action = "remove"
        changes.append(Change(action, filename))

    order = ("resume", "adopt", "replace", "add", "unchanged", "forget", "keep", "remove")
    changes.sort(key=lambda change: order.index(change.action))
    size = len(indexed)
    for change in changes:
        if change.action == "resume":
            entry = state.stickers.get(change.filename)
            if pending.file_unique_id not in indexed:
                size += 1
            if entry and entry.file_unique_id in indexed:
                if size > MAX_STICKERS:
                    raise SyncError(f"{name}: pending replacement needs a free sticker slot")
                size -= 1
        elif change.action == "replace":
            if size == MAX_STICKERS:
                raise SyncError(f"{name}: replacements require a free slot to preserve old artwork")
        elif change.action == "add":
            size += 1
        if size > MAX_STICKERS:
            raise SyncError(f"{name}: planned additions exceed the {MAX_STICKERS}-sticker limit")
    return Plan(name, title, artwork, changes)


async def verified_write(bot: Bot, name: str, operation, is_done) -> list[Sticker]:
    """Check the pack before retrying a write whose result was ambiguous."""
    for attempt in range(ATTEMPTS):
        try:
            await operation()
        except RetryAfter as error:
            wait = error.retry_after
            delay = wait.total_seconds() if isinstance(wait, timedelta) else wait
            if attempt == ATTEMPTS - 1 or delay > 60:
                raise
            await asyncio.sleep(delay)
            continue
        except TelegramError as error:
            remote = await fetch_pack(bot, name) or []
            if is_done(remote):
                return remote
            if (
                not isinstance(error, NetworkError)
                or isinstance(error, BadRequest)
                or attempt == ATTEMPTS - 1
            ):
                raise
            await asyncio.sleep(2**attempt)
        else:
            remote = await fetch_pack(bot, name) or []
            if not is_done(remote):
                raise SyncError(
                    "Telegram acknowledged the write, but the result could not be verified"
                )
            return remote
    raise SyncError("could not verify the Telegram write")


def has_sticker(remote: list[Sticker], file_unique_id: str) -> bool:
    return any(sticker.file_unique_id == file_unique_id for sticker in remote)


async def apply_artwork(
    bot: Bot, user_id: int, plan: Plan, state_file: StateFile, filename: str
) -> None:
    state = state_file.packs[plan.name]
    remote = await fetch_pack(bot, plan.name)
    artwork = plan.artwork[filename]
    previous = state.stickers.get(filename)
    check_unmanaged(remote or [], state)
    if state.pending is None:
        if previous and not has_sticker(remote or [], previous.file_unique_id):
            raise SyncError("the sticker planned for replacement disappeared from the live pack")
        uploaded = await retry(
            lambda: bot.upload_sticker_file(user_id, InputFile(artwork.png, filename), "static")
        )
        if not valid_id(uploaded.file_unique_id) or not valid_id(uploaded.file_id):
            raise SyncError("Telegram returned an invalid uploaded file ID")
        if has_sticker(remote or [], uploaded.file_unique_id):
            if previous and previous.file_unique_id == uploaded.file_unique_id:
                state.stickers[filename] = Entry(uploaded.file_unique_id, artwork.sha256)
                state_file.save()
                return
            raise SyncError("Telegram returned a file ID already present in this pack")
        state.pending = Pending(filename, uploaded.file_unique_id, artwork.sha256, uploaded.file_id)
        state_file.save()

    pending = state.pending
    if not has_sticker(remote or [], pending.file_unique_id):
        sticker = InputSticker(
            sticker=pending.upload_file_id,
            emoji_list=["😺"],
            keywords=[artwork.keyword],
            format="static",
        )
        if remote is None:
            operation = partial(
                bot.create_new_sticker_set, user_id, plan.name, plan.title, [sticker]
            )
        else:
            operation = partial(bot.add_sticker_to_set, user_id, plan.name, sticker)
        remote = await verified_write(
            bot, plan.name, operation, lambda pack: has_sticker(pack, pending.file_unique_id)
        )

    indexed = pack_index(remote)
    old_sticker = indexed.get(previous.file_unique_id) if previous else None
    if old_sticker is not None:
        new_sticker = indexed[pending.file_unique_id]
        # Put the new sticker immediately before the old one. Then removing the old
        # sticker leaves the replacement in its place.
        old_index = remote.index(old_sticker)
        new_index = remote.index(new_sticker)
        position = old_index - (new_index < old_index)
        if new_index != position:
            remote = await verified_write(
                bot,
                plan.name,
                lambda: bot.set_sticker_position_in_set(new_sticker.file_id, position),
                lambda pack: (
                    len(pack) > position
                    and pack[position].file_unique_id == pending.file_unique_id
                    and has_sticker(pack, previous.file_unique_id)
                ),
            )
            old_sticker = pack_index(remote)[previous.file_unique_id]
        await verified_write(
            bot,
            plan.name,
            lambda: bot.delete_sticker_from_set(old_sticker.file_id),
            lambda pack: (
                has_sticker(pack, pending.file_unique_id)
                and not has_sticker(pack, previous.file_unique_id)
            ),
        )

    state.stickers[filename] = Entry(pending.file_unique_id, pending.sha256)
    state.pending = None
    state_file.save()


async def apply_removal(bot: Bot, plan: Plan, state_file: StateFile, filename: str) -> None:
    state = state_file.packs[plan.name]
    entry = state.stickers[filename]
    remote = await fetch_pack(bot, plan.name) or []
    check_unmanaged(remote, state)
    indexed = pack_index(remote)
    if entry.file_unique_id in indexed:
        await verified_write(
            bot,
            plan.name,
            lambda: bot.delete_sticker_from_set(indexed[entry.file_unique_id].file_id),
            lambda pack: not has_sticker(pack, entry.file_unique_id),
        )
    del state.stickers[filename]
    state_file.save()


def describe_error(error: Exception) -> str:
    if isinstance(error, TelegramError):
        # Telegram and transport errors can include request URLs carrying the token.
        return type(error).__name__
    return str(error)


async def synchronize(
    bot: Bot,
    state_file: StateFile,
    poses: list[Pose],
    artwork_by_pose: dict[str, dict[str, Artwork]],
    *,
    user_id: int | None = None,
    allow_removals: bool = False,
) -> int:
    username = (await retry(bot.get_me)).username
    if not username or not re.fullmatch(r"[A-Za-z0-9_]+", username):
        raise SyncError("Telegram did not return a valid bot username")

    plans = []
    errors = []
    for pose in poses:
        title = pose.sticker_title
        try:
            name = pack_name(pose, username)
            plans.append(
                make_plan(
                    name,
                    title,
                    artwork_by_pose[pose.name],
                    state_file.packs.get(name, PackState()),
                    await fetch_pack(bot, name),
                    allow_removals,
                )
            )
        except (SyncError, TelegramError) as error:
            errors.append(f"{title}: {describe_error(error)}")

    for plan in plans:
        print(plan.name)
        for change in plan.changes:
            print(f"  {change.action:10} {change.filename}")

    if errors:
        print("Preflight failed. Telegram writes: 0.", file=sys.stderr)
        for error in errors:
            print(f"  {error}", file=sys.stderr)
        return 1
    if user_id is None:
        print("Dry run complete.")
        return 0

    completed = 0
    requested = sum(
        change.action not in {"unchanged", "keep"} for plan in plans for change in plan.changes
    )
    for plan in plans:
        state = state_file.packs.setdefault(plan.name, PackState())
        for change in plan.changes:
            filename = change.filename
            try:
                if change.action == "adopt":
                    entry = state.stickers[filename]
                    state.stickers[filename] = Entry(
                        entry.file_unique_id, plan.artwork[filename].sha256
                    )
                    state_file.save()
                elif change.action in {"resume", "replace", "add"}:
                    await apply_artwork(bot, user_id, plan, state_file, filename)
                elif change.action == "forget":
                    del state.stickers[filename]
                    state_file.save()
                else:
                    continue
                completed += 1
            except (OSError, SyncError, TelegramError) as error:
                errors.append(f"{plan.name}: {change.action} {filename}: {describe_error(error)}")
                break

    if not errors:
        for plan in plans:
            for change in plan.changes:
                if change.action != "remove":
                    continue
                try:
                    await apply_removal(bot, plan, state_file, change.filename)
                    completed += 1
                except (OSError, SyncError, TelegramError) as error:
                    errors.append(f"{plan.name}: remove {change.filename}: {describe_error(error)}")
                    break

    print(f"Publish finished: {completed}/{requested} planned changes completed.")
    for error in errors:
        print(f"  {error}", file=sys.stderr)
    return int(bool(errors))


async def run(args: argparse.Namespace) -> int:
    poses = list(POSES.values())
    artwork_by_pose = preflight(poses)
    token = os.environ.get("CAT_STICKER_MAKER_BOT_TOKEN")
    if not token:
        raise SyncError("set CAT_STICKER_MAKER_BOT_TOKEN to query Telegram")
    user_id = None
    if args.publish:
        value = os.environ.get("TELEGRAM_USER_ID", "")
        if not value.isascii() or not value.isdecimal() or not 0 < int(value) < 2**52:
            raise SyncError(
                "set TELEGRAM_USER_ID to the positive Telegram user ID of the pack owner"
            )
        user_id = int(value)
    async with Bot(token) as bot:
        if args.inspect:
            await inspect_packs(bot, poses, artwork_by_pose, args.inspect)
            return 0
        return await synchronize(
            bot,
            StateFile(args.state),
            poses,
            artwork_by_pose,
            user_id=user_id,
            allow_removals=args.allow_removals,
        )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, default=Path(".cat-sticker-state.json"))
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--publish", action="store_true", help="apply the plan to Telegram")
    modes.add_argument(
        "--inspect", type=Path, help="write a read-only pack inventory to a new directory"
    )
    parser.add_argument(
        "--allow-removals",
        action="store_true",
        help="include managed stickers whose PNG was deleted",
    )
    args = parser.parse_args()
    try:
        if args.publish:
            with publish_lock(args.state):
                return asyncio.run(run(args))
        return asyncio.run(run(args))
    except (OSError, SyncError, TelegramError) as error:
        print(f"Sticker sync failed: {describe_error(error)}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
