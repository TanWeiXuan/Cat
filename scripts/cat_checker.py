"""Validate a cat PNG and write its preliminary check report."""

import argparse
from dataclasses import dataclass
from enum import StrEnum
from functools import reduce
from hashlib import sha256
from os import fsencode
from pathlib import Path
from re import findall
from struct import error as StructError
from typing import BinaryIO

from common.config import BACKGROUND_RGBA, BASE_DIR, POSES, Pose
from common.validation import cat_name, validate_path
from PIL import Image, ImageChops

REPORT_OUTPUT_FOLDER_PATH = BASE_DIR / "reports"
REPORT_SUFFIX = "_preliminary_check_report.md"
CHECK_LABELS = {
    "valid_png": "Image file is a valid PNG",
    "valid_name": "Image file has a valid name",
    "valid_dimensions": "Image dimensions match the template",
    "within_template_outline": "Drawing stays within the template outline",
}


class Status(StrEnum):
    PASSED = "passed"
    FAILED = "failed"
    SKIPPED = "skipped"


@dataclass(frozen=True)
class CheckResult:
    path: str
    checks: dict[str, Status]

    @property
    def failed(self) -> bool:
        return Status.FAILED in self.checks.values()


def template_color_mask(
    channels: tuple[Image.Image, ...], color: tuple[int, int, int, int]
) -> Image.Image:
    return reduce(
        ImageChops.multiply,
        (
            channel.point([255 if value == component else 0 for value in range(256)])
            for channel, component in zip(channels, color, strict=True)
        ),
    )


def check_if_within_template_outline_highlight_changes(
    template_image: Image.Image, cat_image: Image.Image
) -> tuple[bool, Image.Image]:
    template = template_image.convert("RGBA")
    cat = cat_image.convert("RGBA")
    channels = template.split()
    # A difference in any channel counts, including alpha and RGB under transparency.
    difference = ImageChops.difference(template, cat)
    changed = reduce(ImageChops.lighter, difference.split()).point([0] + [255] * 255)
    violations = ImageChops.multiply(changed, template_color_mask(channels, BACKGROUND_RGBA))
    decorations = ImageChops.multiply(changed, template_color_mask(channels, (255, 255, 255, 255)))

    overlay = Image.new("RGBA", template.size)
    overlay.paste((255, 0, 0, 128), mask=violations)
    overlay.paste((0, 0, 255, 128), mask=decorations)
    return violations.getbbox() is None, Image.alpha_composite(cat, overlay)


def load_png(
    source: BinaryIO | None, expected_size: tuple[int, int]
) -> tuple[bool, Image.Image | None]:
    if source is None:
        return False, None
    try:
        with Image.open(source, formats=("PNG",)) as image:
            size = image.size
            image.verify()
        if size != expected_size:
            return True, None
        source.seek(0)
        with Image.open(source, formats=("PNG",)) as image:
            return True, image.convert("RGBA")
    except (OSError, SyntaxError, ValueError, EOFError, StructError, Image.DecompressionBombError):
        return False, None


def generate_markdown_report(result: CheckResult) -> str:
    name = "".join(char if char.isprintable() else ascii(char)[1:-1] for char in result.path)
    delimiter = "`" * (1 + max(map(len, findall(r"`+", name)), default=0))
    lines = [
        f"### Preliminary checks for {delimiter} {name} {delimiter}",
        "",
        "| Check | Status |",
        "| :--- | :---: |",
    ]
    for key, label in CHECK_LABELS.items():
        lines.append(f"| {label} | {result.checks[key].value.capitalize()} |")
    return "\n".join(lines) + "\n"


def check_cat(path: Path, pose: Pose, report_dir: Path, source: BinaryIO | None) -> CheckResult:
    checks = dict.fromkeys(CHECK_LABELS, Status.SKIPPED)
    try:
        cat_name(path, pose)
        valid_name = path.parent == Path(pose.folder)
    except ValueError:
        valid_name = False
    checks["valid_name"] = Status.PASSED if valid_name else Status.FAILED

    annotated_image = None
    with Image.open(pose.template) as template:
        valid_png, cat = load_png(source, template.size)
        checks["valid_png"] = Status.PASSED if valid_png else Status.FAILED
        if valid_png:
            checks["valid_dimensions"] = Status.FAILED if cat is None else Status.PASSED
        if cat is not None and valid_name:
            inside, annotated_image = check_if_within_template_outline_highlight_changes(
                template, cat
            )
            checks["within_template_outline"] = Status.PASSED if inside else Status.FAILED

    result = CheckResult(path.as_posix(), checks)
    report_stem = path.stem
    if not valid_name or len(fsencode(report_stem + REPORT_SUFFIX)) > 255:
        # Invalid or exceptionally long filenames still get one safe, distinct report.
        report_stem = f"submission-{sha256(fsencode(path)).hexdigest()}"
    report_dir.mkdir(parents=True, exist_ok=True)
    annotation_path = report_dir / f"{report_stem}_changes.png"
    if annotated_image is None:
        annotation_path.unlink(missing_ok=True)
    else:
        annotated_image.save(annotation_path)
    (report_dir / f"{report_stem}{REPORT_SUFFIX}").write_text(
        generate_markdown_report(result), encoding="utf-8"
    )
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input_filepath", type=validate_path, help="Path to a cat image")
    parser.add_argument("--report-dir", type=Path, default=REPORT_OUTPUT_FOLDER_PATH)
    args = parser.parse_args()

    image_path = args.input_filepath.absolute()
    poses_by_folder = {pose.folder: pose for pose in POSES.values()}
    for parent in image_path.parents:
        if parent.name in poses_by_folder:
            pose = poses_by_folder[parent.name]
            path = Path(pose.folder) / image_path.relative_to(parent)
            break
    else:
        parser.error("Expected a cat image under cats/ or cats_2/")

    with image_path.open("rb") as source:
        result = check_cat(path, pose, args.report_dir, source)
    print(f"Checked {result.path!r}. Reports written to {args.report_dir}.")
    return int(result.failed)


if __name__ == "__main__":
    raise SystemExit(main())
