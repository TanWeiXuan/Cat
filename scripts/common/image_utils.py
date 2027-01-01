"""Exact colour matching for cat templates and their derived images."""

from functools import reduce

from PIL import Image, ImageChops


def color_mask(channels: tuple[Image.Image, ...], color: tuple[int, ...]) -> Image.Image:
    """Select pixels matching every supplied channel, including alpha when provided."""
    return reduce(
        ImageChops.multiply,
        (
            channel.point([255 if value == component else 0 for value in range(256)])
            for channel, component in zip(channels, color, strict=True)
        ),
    )
