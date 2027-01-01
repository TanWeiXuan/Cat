"""Copy a cat's face to another pose. Drawings outside the face may need manual edits."""

import argparse
from pathlib import Path

from PIL import Image

from common.validation import cat_name, pose_for, validate_path

CAT_REGIONS = [(1075, 115, 1520, 465), (1150, 115, 1480, 550)]


def convert_cat(cat_image_path: Path, template_image_path: Path, *, force: bool = False) -> Path:
    name = cat_name(cat_image_path, pose_for(cat_image_path))
    pose = pose_for(template_image_path)
    target = pose.directory / f"{pose.prefix}{name}.png"
    if target.is_symlink() or target.resolve() in {
        cat_image_path.resolve(),
        template_image_path.resolve(),
    }:
        raise ValueError("Cannot overwrite the input, template or a symbolic link.")

    with Image.open(cat_image_path) as source, Image.open(template_image_path) as template:
        if source.size != template.size:
            raise ValueError("Cat and template dimensions differ.")
        converted = template.convert("RGBA")
        for box in CAT_REGIONS:
            face = source.crop(box).convert("RGBA")
            converted.paste(face, box[:2], face)

    # Exclusive creation protects drawings even if another conversion ran concurrently.
    try:
        with target.open("wb" if force else "xb") as output:
            converted.save(output, format="PNG")
    except FileExistsError as error:
        raise FileExistsError(
            f"{target.name} already exists. Use --force to replace it."
        ) from error
    return target


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input_cat_filepath", type=validate_path)
    parser.add_argument("input_template_filepath", type=validate_path)
    parser.add_argument("--force", action="store_true", help="Replace an existing output cat.")
    args = parser.parse_args()
    try:
        result = convert_cat(
            args.input_cat_filepath, args.input_template_filepath, force=args.force
        )
    except (ValueError, OSError) as error:
        parser.error(str(error))
    print(f"Saved {result}")


if __name__ == "__main__":
    main()
