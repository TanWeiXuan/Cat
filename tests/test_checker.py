import json
import subprocess

import pytest
from cat_checker import check_if_within_template_outline_highlight_changes
from cat_pr_checks import check_pull_request
from common.config import BACKGROUND_RGBA, POSES
from PIL import Image


def test_pillow_masks_match_original_annotations():
    white = (255, 255, 255, 255)
    black = (0, 0, 0, 255)
    transparent_white = (255, 255, 255, 0)
    template = Image.new("RGBA", (6, 1))
    template.putdata([BACKGROUND_RGBA, BACKGROUND_RGBA, white, white, black, transparent_white])
    cat = Image.new("RGBA", template.size)
    cat.putdata(
        [BACKGROUND_RGBA, (*BACKGROUND_RGBA[:3], 254), (254, 255, 255, 255), white, white, black]
    )

    # The original loop marked any changed blue-background pixel red and any
    # changed opaque-white pixel blue. All other pixels passed through.
    overlay = Image.new("RGBA", template.size)
    overlay.putpixel((1, 0), (255, 0, 0, 128))
    overlay.putpixel((2, 0), (0, 0, 255, 128))
    inside, annotated = check_if_within_template_outline_highlight_changes(template, cat)
    assert not inside
    assert annotated.tobytes() == Image.alpha_composite(cat, overlay).tobytes()

    cat.putpixel((1, 0), BACKGROUND_RGBA)
    inside, _ = check_if_within_template_outline_highlight_changes(template, cat)
    assert inside


@pytest.fixture
def git_repo(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    monkeypatch.setattr("common.config.BASE_DIR", repo)

    def git(*args):
        return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()

    git("init", "-q", "-b", "main")
    git("config", "user.name", "Cat check test")
    git("config", "user.email", "test@example.com")

    for pose in POSES.values():
        pose.template.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGBA", (3, 2), BACKGROUND_RGBA).save(pose.template)
        pose.directory.mkdir()

    return repo, git


def test_whole_pr_writes_all_reports_before_failing(git_repo, tmp_path):
    repo, git = git_repo
    sitting, standing = POSES.values()

    upstream_cat = sitting.directory / "cat_sitting_upstream.png"
    upstream_cat.write_bytes(sitting.template.read_bytes())
    git("add", ".")
    git("commit", "-qm", "Base artwork")

    git("switch", "-qc", "contribution")
    (sitting.directory / "cat_sitting_shared.png").write_bytes(sitting.template.read_bytes())
    git("add", ".")
    git("commit", "-qm", "Add a sitting cat")
    (standing.directory / "cat_standing_shared.png").write_bytes(standing.template.read_bytes())

    (sitting.directory / "cat_sitting_malformed.png").write_bytes(b"\x89PNG\x0d\x0a\x1a\x0a")
    Image.new("RGBA", (2, 2)).save(sitting.directory / "cat_sitting_mismatched.png")
    (sitting.directory / "cat_sitting_.png").write_bytes(sitting.template.read_bytes())
    (sitting.directory / "cat_sitting_link.png").symlink_to(upstream_cat)
    unexpected_path = "cats/cat_sitting_space\nand tab\t.png"
    (repo / unexpected_path).write_bytes(sitting.template.read_bytes())

    with Image.open(sitting.template) as altered:
        altered.putpixel((0, 0), (154, 217, 234, 255))
        altered.save(sitting.directory / "cat_sitting_outside.png")

    git("add", ".")
    git("commit", "-qm", "Add more cats and invalid examples")
    head = git("rev-parse", "HEAD")

    git("switch", "-q", "main")
    Image.new("RGBA", (2, 2)).save(upstream_cat)
    git("add", ".")
    git("commit", "-qm", "Change upstream cat")
    base = git("rev-parse", "HEAD")

    out = tmp_path / "check-results"
    assert check_pull_request(repo, base, head, out)
    summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    results = {result["path"]: result["checks"] for result in summary["results"]}

    assert len(results) == 8
    assert "cats/cat_sitting_upstream.png" not in results
    for folder, prefix in (("cats", "cat_sitting"), ("cats_2", "cat_standing")):
        stem = f"{prefix}_shared"
        assert set(results[f"{folder}/{stem}.png"].values()) == {"passed"}
        assert (out / f"reports/{stem}_preliminary_check_report.md").is_file()
        assert (out / f"reports/{stem}_changes.png").is_file()

    assert results["cats/cat_sitting_malformed.png"] == {
        "valid_png": "failed",
        "valid_name": "passed",
        "valid_dimensions": "skipped",
        "within_template_outline": "skipped",
    }
    assert results["cats/cat_sitting_mismatched.png"]["valid_dimensions"] == "failed"
    assert results["cats/cat_sitting_mismatched.png"]["within_template_outline"] == "skipped"
    assert results["cats/cat_sitting_.png"]["valid_name"] == "failed"
    assert results["cats/cat_sitting_link.png"]["valid_png"] == "failed"
    assert results[unexpected_path]["valid_name"] == "failed"
    assert results["cats/cat_sitting_outside.png"]["within_template_outline"] == "failed"
    assert (out / "reports/cat_sitting_outside_changes.png").is_file()
    assert len(list((out / "reports").glob("*_preliminary_check_report.md"))) == 8
    png_report = out / "reports/cat_sitting_malformed_preliminary_check_report.md"
    report = png_report.read_text(encoding="utf-8")
    assert "| Image file is a valid PNG | Failed |" in report
    assert "| Image dimensions match the template | Skipped |" in report


def test_no_cat_changes_write_empty_summary(git_repo, tmp_path):
    repo, git = git_repo
    git("add", ".")
    git("commit", "-qm", "Base artwork")
    revision = git("rev-parse", "HEAD")

    out = tmp_path / "check-results"
    assert not check_pull_request(repo, revision, revision, out)
    assert json.loads((out / "summary.json").read_text(encoding="utf-8")) == {
        "version": 1,
        "results": [],
    }
