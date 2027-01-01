"""Canonical layout and drawing geometry shared by all cat tools."""

from dataclasses import dataclass
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[2]
BACKGROUND_RGBA = (153, 217, 234, 255)


@dataclass(frozen=True)
class Pose:
    name: str
    folder: str
    roi: tuple[int, int, int, int]

    @property
    def prefix(self) -> str:
        return f"cat_{self.name}_"

    @property
    def directory(self) -> Path:
        return BASE_DIR / self.folder

    @property
    def template(self) -> Path:
        return BASE_DIR / "cat_templates" / f"{self.prefix}template.png"

    @property
    def sticker_title(self) -> str:
        return f"{self.name.title()} Cats"


POSES = {
    "sitting": Pose("sitting", "cats", (445, 115, 1750, 1420)),
    "standing": Pose("standing", "cats_2", (540, 115, 1705, 1280)),
}
