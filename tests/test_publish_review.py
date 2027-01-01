import io
import json
import zipfile
from unittest.mock import Mock

import publish_review as review
import pytest

CAT = "cats/cat_sitting_smile.png"


def summary(name=CAT, status="passed"):
    stream = io.BytesIO()
    entry = {"path": name, "checks": dict.fromkeys(review.CHECKS, status)}
    with zipfile.ZipFile(stream, "w") as archive:
        archive.writestr("summary.json", json.dumps({"version": 1, "results": [entry]}))
    return stream.getvalue()


def test_report_must_match_pr():
    with pytest.raises(ValueError):
        review.read_summary(summary(), {CAT: "a", "cats/cat_sitting_other.png": "b"})
    with pytest.raises(ValueError):
        review.read_summary(summary("unrelated"), {CAT: "a"})
    with pytest.raises(KeyError):
        review.read_summary(summary(status="unknown"), {CAT: "a"})


@pytest.fixture
def mock_run(tmp_path, monkeypatch):
    event = tmp_path / "event.json"
    run = {
        "head_repository": {"owner": {"login": "contributor"}, "id": 42},
        "head_branch": "drawing",
        "head_sha": "123456789",
        "id": 987,
        "conclusion": "success",
        "html_url": "https://github.com/example/run",
    }
    event.write_text(json.dumps({"workflow_run": run}))
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event))
    monkeypatch.setenv("OAI_API_KEY", "mock")
    monkeypatch.setenv("CAT_REVIEW_MODEL", "test-model")
    monkeypatch.setattr(review, "critique", Mock(return_value="A good cat. Rating: 9/10"))
    pr = {"number": 3, "draft": False, "head": {"sha": run["head_sha"], "repo": {"id": 42}}}
    routes = {
        "pulls?state=open&base=main&head=contributor%3Adrawing": [pr],
        "pulls/3/files?per_page=100": [{"filename": CAT, "sha": "abc", "status": "added"}],
        "issues/3/comments?per_page=100": [],
        "actions/runs/987/artifacts?name=cat-check-results": {
            "artifacts": [{"id": 1, "expired": False, "size_in_bytes": 1000}]
        },
        "actions/artifacts/1/zip": summary(),
    }
    writes = []

    def fake_api(endpoint, **kwargs):
        if "body" in kwargs:
            writes.append((endpoint, kwargs["body"]["body"]))
        else:
            return routes[endpoint]

    monkeypatch.setattr(review, "github", fake_api)
    return pr, routes, writes


def test_review_only_once_per_blob(mock_run):
    pr, routes, writes = mock_run
    review.main()
    endpoint, body = writes.pop()
    assert endpoint == "issues/3/comments"
    assert "9/10" in body
    routes["issues/3/comments?per_page=100"].append(
        {"user": {"login": "github-actions[bot]"}, "body": body, "id": 456}
    )
    review.main()
    assert writes == [("issues/comments/456", body)]
    review.critique.assert_called_once_with(CAT, "abc", "test-model")


def test_skip_unmatched_head(mock_run):
    pr, _, writes = mock_run
    pr["head"]["sha"] = "new"
    review.main()
    assert not writes
    review.critique.assert_not_called()


def test_skip_draft_and_failed_checks(mock_run):
    pr, routes, writes = mock_run
    pr["draft"] = True
    review.main()
    assert "✅" in writes[0][1]
    pr["draft"] = False
    routes["actions/artifacts/1/zip"] = summary(status="failed")
    review.main()
    assert writes[1][1].count("❌") >= 4
    review.critique.assert_not_called()


def test_modified_workflow_cannot_supply_results(mock_run):
    _, routes, writes = mock_run
    routes["pulls/3/files?per_page=100"].append(
        {
            "filename": ".github/workflows/perform-preliminary-cat-checks.yml",
            "sha": "changed",
            "status": "modified",
        }
    )
    review.main()
    assert "manually" in writes[0][1]
    review.critique.assert_not_called()
