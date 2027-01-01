import json
from dataclasses import asdict, dataclass
from hashlib import file_digest
from html import escape
from io import BytesIO
from pathlib import Path
from urllib.parse import quote

from common.config import BASE_DIR, POSES, Pose
from common.validation import cat_name
from PIL import Image
from PIL import __version__ as pillow_version

DISPLAY_WIDTH = 200
PREVIEW_WIDTH = DISPLAY_WIDTH * 2
CATS_PER_ROW = 3
START_MARKER = b"<!-- BEGIN CAT GALLERY -->"
END_MARKER = b"<!-- END CAT GALLERY -->"


@dataclass(frozen=True)
class CatEntry:
    pose: str
    name: str
    image: str
    thumbnail: str


def preview_directory(pose: Pose) -> Path:
    return Path("scripts/misc") / f"jpeg_{pose.folder}"


def collect_entries(root: Path) -> list[CatEntry]:
    return [
        CatEntry(
            pose=pose.name,
            name=cat_name(path, pose),
            image=path.relative_to(root).as_posix(),
            thumbnail=(preview_directory(pose) / path.with_suffix(".jpg").name).as_posix(),
        )
        for pose in POSES.values()
        for path in sorted((root / pose.folder).glob("*.png"))
        if path.is_file()
    ]


def readme_sections(readme: bytes) -> tuple[bytes, bytes, bytes]:
    lines = readme.splitlines(keepends=True)
    starts = [index for index, line in enumerate(lines) if line.rstrip(b"\r\n") == START_MARKER]
    ends = [index for index, line in enumerate(lines) if line.rstrip(b"\r\n") == END_MARKER]
    if len(starts) != 1 or len(ends) != 1 or starts[0] >= ends[0]:
        raise ValueError(
            "README.md must contain one standalone start and end gallery marker in order"
        )
    start, end = starts[0], ends[0]
    return b"".join(lines[: start + 1]), b"".join(lines[end:]), lines[start][len(START_MARKER) :]


def preview_is_current(path: Path, signature: bytes) -> bool:
    try:
        with Image.open(path) as image:
            if image.format == "JPEG" and image.info.get("comment") == signature:
                image.load()
                return True
    except OSError:
        return False
    return False


def render_preview(path: Path, destination: Path) -> bytes | None:
    with path.open("rb") as source:
        digest = file_digest(source, "sha256").hexdigest()
        # Change the version when the rendering settings change.
        signature = f"cat-gallery-v1 {pillow_version} {PREVIEW_WIDTH} {digest}".encode("ascii")
        if preview_is_current(destination, signature):
            return None
        source.seek(0)
        with Image.open(source) as image:
            rgba = image.convert("RGBA")
    height = round(rgba.height * PREVIEW_WIDTH / rgba.width)
    rgba.thumbnail((PREVIEW_WIDTH, max(1, height)), Image.Resampling.LANCZOS)
    background = Image.new("RGB", rgba.size, "white")
    background.paste(rgba, mask=rgba.getchannel("A"))
    output = BytesIO()
    background.save(output, "JPEG", quality=85, optimize=True, progressive=True, comment=signature)
    return output.getvalue()


def gallery_table(cats: list[CatEntry]) -> str:
    images = []
    captions = []
    for cat in cats:
        alt_name = escape(cat.name)
        name = alt_name.replace("$", "&#36;").replace("_", "&#95;")
        images.append(
            f'<img loading="lazy" src="{quote(cat.thumbnail)}" width="{DISPLAY_WIDTH}" '
            f'alt="{cat.pose.capitalize()} cat, {alt_name}" />'
        )
        captions.append(f"[{name}]({quote(cat.image)})")
    rows = (images, [":---:"] * len(cats), captions)
    return "\n".join(f"|{'|'.join(row)}|" for row in rows)


def render_gallery(entries: list[CatEntry]) -> str:
    sections = []
    for pose in POSES:
        cats = [cat for cat in entries if cat.pose == pose]
        tables = [
            gallery_table(cats[index : index + CATS_PER_ROW])
            for index in range(0, len(cats), CATS_PER_ROW)
        ]
        summary = f"<details>\n<summary>{pose.capitalize()} cats ({len(cats)})</summary>"
        sections.append("\n\n".join([summary, *tables, "</details>"]))
    return f"\n{len(entries)} cats in the collection.\n\n" + "\n\n".join(sections) + "\n\n"


def write_if_changed(path: Path, content: bytes) -> None:
    if not path.exists() or path.read_bytes() != content:
        path.write_bytes(content)


def update_gallery(root: Path = BASE_DIR) -> None:
    readme_path = root / "README.md"
    before, after, newline = readme_sections(readme_path.read_bytes())
    entries = collect_entries(root)
    previews = {}
    for cat in entries:
        path = root / cat.thumbnail
        previews[path] = render_preview(root / cat.image, path)
    gallery = render_gallery(entries).encode("utf-8").replace(b"\n", newline)
    catalogue = json.dumps([asdict(cat) for cat in entries], ensure_ascii=False, indent=2) + "\n"

    for pose in POSES.values():
        directory = root / preview_directory(pose)
        directory.mkdir(parents=True, exist_ok=True)
        for path in directory.glob(f"{pose.prefix}*.jpg"):
            if path.is_file() and path not in previews:
                path.unlink()
    for path, content in previews.items():
        if content is not None:
            path.write_bytes(content)
    write_if_changed(readme_path, before + gallery + after)
    write_if_changed(root / "cats.json", catalogue.encode("utf-8"))


def main() -> None:
    try:
        update_gallery()
    except (OSError, ValueError) as error:
        raise SystemExit(f"Could not update the cat gallery: {error}") from error


if __name__ == "__main__":
    main()
