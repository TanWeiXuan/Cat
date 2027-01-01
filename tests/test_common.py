import argparse
from pathlib import Path

import pytest
from common.config import POSES
from common.validation import cat_name, pose_for, validate_path


@pytest.mark.parametrize("pose", POSES.values())
def test_layout_and_historical_names(pose):
    assert pose.template.is_file()
    for path in pose.directory.glob("*.png"):
        assert pose_for(path) == pose
        assert cat_name(path, pose)


@pytest.mark.parametrize(
    "filename",
    [
        "cat_sitting_.png",
        "cat_sitting_..png",
        "cat_standing_a.png",
        "cat_sitting_a.jpg",
        "cat_sitting_\n.png",
    ],
)
def test_invalid_name(filename):
    with pytest.raises(ValueError):
        cat_name(Path(filename), POSES["sitting"])


def test_reject_directories(tmp_path):
    with pytest.raises(argparse.ArgumentTypeError):
        validate_path(str(tmp_path))


def test_background_mask_selects_only_exact_channels():
    from common.config import BACKGROUND_RGBA
    from common.image_utils import color_mask
    from PIL import Image

    image = Image.new("RGBA", (3, 1))
    image.putdata([BACKGROUND_RGBA, (153, 217, 233, 255), (153, 217, 234, 0)])
    assert color_mask(image.split(), BACKGROUND_RGBA).tobytes() == bytes([255, 0, 0])
    assert color_mask(image.split()[:3], BACKGROUND_RGBA[:3]).tobytes() == bytes([255, 0, 255])
