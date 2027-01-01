"""Validate paths and identify each cat by pose and descriptive name."""

import argparse
import re
from pathlib import Path

from common.config import POSES, Pose


def validate_path(filepath: str) -> Path:
    path = Path(filepath)
    if not path.is_file():
        raise argparse.ArgumentTypeError(f"Expected a file: {filepath}")
    return path


def cat_name(path: Path, pose: Pose) -> str:
    # Keep historical names like $_$ and ^_^ valid.
    if path.name.startswith(pose.prefix) and path.suffix == ".png":
        name = path.stem[len(pose.prefix) :]
        if re.fullmatch(r"[\w$^.-]+", name) and name.strip("."):
            return name
    raise ValueError(f"Expected {pose.prefix}<name>.png, got {path.name!r}")


def pose_for(path: Path) -> Pose:
    for pose in POSES.values():
        if path.name.startswith(pose.prefix):
            cat_name(path, pose)
            return pose
    raise ValueError(f"Unknown pose in {path.name!r}")
