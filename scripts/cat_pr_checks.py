"""Check every submitted cat PNG in the diff from the PR merge base."""

import argparse
import json
import subprocess
from dataclasses import asdict
from os import fsdecode
from pathlib import Path
from tempfile import TemporaryFile
from typing import BinaryIO

from cat_checker import check_cat
from common.config import POSES


def git(
    repo: Path, *args: str, stdout: int | BinaryIO = subprocess.PIPE
) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        stdout=stdout,
        check=True,
    )


def check_pull_request(repo: Path, base: str, head: str, output_dir: Path) -> bool:
    # Paths and object IDs come from NUL-delimited Git records, never from shell commands
    # assembled from filenames. Reading blobs also avoids following checkout symlinks.
    merge_base = git(repo, "merge-base", "--", base, head).stdout.decode().strip()
    poses_by_folder = {pose.folder: pose for pose in POSES.values()}
    records = git(
        repo,
        "diff",
        "--raw",
        "-z",
        "--no-renames",
        "--no-abbrev",
        "--diff-filter=AMT",
        "--end-of-options",
        merge_base,
        head,
        "--",
        *poses_by_folder,
    ).stdout.split(b"\0")[:-1]
    results = []
    report_dir = output_dir / "reports"
    for metadata, path_bytes in zip(records[0:-1:2], records[1::2], strict=True):
        path = Path(fsdecode(path_bytes))
        if len(path.parts) < 2 or not path.name.lower().endswith(".png"):
            continue
        pose = poses_by_folder[path.parts[0]]
        _, mode, _, blob_id, _ = metadata.split()
        if mode in (b"100644", b"100755"):
            with TemporaryFile() as source:
                git(repo, "cat-file", "blob", blob_id.decode(), stdout=source)
                source.seek(0)
                results.append(check_cat(path, pose, report_dir, source))
        else:
            results.append(check_cat(path, pose, report_dir, None))

    output_dir.mkdir(parents=True, exist_ok=True)
    summary = {"version": 1, "results": [asdict(result) for result in results]}
    (output_dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return any(result.failed for result in results)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True, type=Path)
    parser.add_argument("--base", required=True)
    parser.add_argument("--head", required=True)
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args()
    return int(check_pull_request(args.repo, args.base, args.head, args.output_dir))


if __name__ == "__main__":
    raise SystemExit(main())
