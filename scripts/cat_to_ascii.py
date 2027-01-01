"""Convert cats to ASCII art, inspired by gouwsxander/ascii-view."""

import argparse
import os
from bisect import bisect_left
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFont

from common.config import BACKGROUND_RGBA
from common.validation import pose_for

ASCII_BRIGHTNESS_CHARS = (
    r"   ':_,^=;><+!rc*/z?sLTv)J7(|Fi{C}fI31tlu[neoZ5Yxjya]2ESwqkP6h9d4VpOGbUAKXHm8RD#$Bg0MNWQ%&@"
)
ASCII_BRIGHTNESS_VALS = [
    0,
    0.0829,
    0.0848,
    0.1227,
    0.1403,
    0.1559,
    0.185,
    0.2183,
    0.2417,
    0.2571,
    0.2852,
    0.2902,
    0.2919,
    0.3099,
    0.3192,
    0.3232,
    0.3294,
    0.3384,
    0.3609,
    0.3619,
    0.3667,
    0.3737,
    0.3747,
    0.3838,
    0.3921,
    0.396,
    0.3984,
    0.3993,
    0.4075,
    0.4091,
    0.4101,
    0.42,
    0.423,
    0.4247,
    0.4274,
    0.4293,
    0.4328,
    0.4382,
    0.4385,
    0.442,
    0.4473,
    0.4477,
    0.4503,
    0.4562,
    0.458,
    0.461,
    0.4638,
    0.4667,
    0.4686,
    0.4693,
    0.4703,
    0.4833,
    0.4881,
    0.4944,
    0.4953,
    0.4992,
    0.5509,
    0.5567,
    0.5569,
    0.5591,
    0.5602,
    0.5602,
    0.565,
    0.5776,
    0.5777,
    0.5818,
    0.587,
    0.5972,
    0.5999,
    0.6043,
    0.6049,
    0.6093,
    0.6099,
    0.6465,
    0.6561,
    0.6595,
    0.6631,
    0.6714,
    0.6759,
    0.6809,
    0.6816,
    0.6925,
    0.7039,
    0.7086,
    0.7235,
    0.7302,
    0.7332,
    0.7602,
    0.7834,
    0.8037,
    0.9999,
]
ASCII_BRIGHTNESS_LUT = "".join(
    ASCII_BRIGHTNESS_CHARS[
        min(bisect_left(ASCII_BRIGHTNESS_VALS, value / 255), len(ASCII_BRIGHTNESS_CHARS) - 1)
    ]
    for value in range(256)
)


def prepare_cat_image(cat_image_path: Path, roi: tuple[int, int, int, int]) -> Image.Image:
    with Image.open(cat_image_path) as source:
        image = source.crop(roi).convert("RGB")
    # Keep antialiased outline pixels intact.
    mask = Image.new("RGB", image.size, BACKGROUND_RGBA[:3])
    r, g, b = ImageChops.difference(image, mask).split()
    background = ImageChops.lighter(ImageChops.lighter(r, g), b).point([255] + [0] * 255)
    image.paste((0, 0, 0), mask=background)
    return image


def resize_image_for_ascii(
    image: Image.Image, max_dims=(250, 250), char_h_to_w_ratio=2.0
) -> Image.Image:
    max_width, max_height = max_dims
    scale = min(max_width / image.width, max_height * char_h_to_w_ratio / image.height)
    size = (
        max(1, round(image.width * scale)),
        max(1, round(image.height * scale / char_h_to_w_ratio)),
    )
    return image.resize(size, Image.Resampling.LANCZOS)


def image_to_ascii(image: Image.Image) -> str:
    text = "".join(ASCII_BRIGHTNESS_LUT[v] for v in image.convert("L").tobytes())
    return "\n".join(text[i : i + image.width] for i in range(0, len(text), image.width))


def video_to_frames(video_path: Path) -> tuple[int, list[Image.Image]]:
    import cv2

    frames = []
    cap = cv2.VideoCapture(str(video_path))
    fps = cap.get(cv2.CAP_PROP_FPS)
    print(f"Converting video {video_path} to frames...")
    while True:
        ret, frame = cap.read()
        if not ret:
            break
        frame_rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        pil_image = Image.fromarray(frame_rgb)
        frames.append(pil_image)
    cap.release()
    return int(fps), frames


def ascii_to_image(ascii_art: str) -> Image.Image:
    font_path = Path(__file__).parent.resolve() / "misc" / "consolas" / "consolas.ttf"
    font_size = 12
    font = ImageFont.truetype(str(font_path), font_size)

    # Compute image dimensions based on longest line and line count
    lines = ascii_art.splitlines()
    line_count = len(lines)
    _, _, img_width, _ = font.getbbox(lines[0], anchor="lt")  # assume monospaced font
    img_height = font_size * line_count
    img = Image.new("RGB", (img_width, img_height), color="black")

    draw = ImageDraw.Draw(img)
    y = 0
    for line in lines:
        draw.text((0, y), line, fill="white", font=font)
        y += font_size

    return img


def frames_to_video(frames: list[Image.Image], output_path: Path, fps: int) -> None:
    import cv2
    import numpy as np

    if len(frames) == 0:
        print("No frames to convert to video.")
        return

    frame_width, frame_height = frames[0].size
    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    video_writer = cv2.VideoWriter(str(output_path), fourcc, fps, (frame_width, frame_height))

    for frame in frames:
        frame_bgr = cv2.cvtColor(np.array(frame), cv2.COLOR_RGB2BGR)
        video_writer.write(frame_bgr)

    video_writer.release()
    print(f"Video saved to {output_path}")


def dimension(value: str) -> int:
    number = int(value)
    if not 1 <= number <= 250:
        raise argparse.ArgumentTypeError("Expected a dimension between 1 and 250.")
    return number


def render(args: list[str] | None = None) -> str:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("filename", help="A cat PNG filename from the gallery.")
    parser.add_argument("--mh", type=dimension, default=250, help="Maximum height (1–250).")
    parser.add_argument("--mw", type=dimension, default=250, help="Maximum width (1–250).")
    options = parser.parse_args(args)
    filename = Path(options.filename)
    if filename.name != options.filename:
        parser.error("Use a filename without a directory.")
    try:
        pose = pose_for(filename)
    except ValueError as error:
        parser.error(str(error))
    path = pose.directory / filename
    if not path.is_file() or path.is_symlink():
        parser.error("Unknown cat. Choose a PNG from the gallery.")
    image = prepare_cat_image(path, pose.roi)
    return image_to_ascii(resize_image_for_ascii(image, (options.mw, options.mh)))


def main() -> None:
    comment = os.getenv("ASCII_CAT_COMMENT")
    if comment is None:
        print(render())
        return
    # Discussion input is data. Only CLI arguments accepted by render are supported.
    try:
        art = render(comment.removeprefix("/ascii-cat ").split())
    except SystemExit:
        print("Choose a gallery PNG, e.g. `/ascii-cat cat_sitting_0.png --mw 80 --mh 40` (1–250).")
        return
    print(f"```\n{art}\n```")


if __name__ == "__main__":
    main()
