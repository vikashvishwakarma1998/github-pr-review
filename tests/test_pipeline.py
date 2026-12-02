from unittest.mock import MagicMock, patch

import pytest

from src.pipeline import review_and_post
from src.schema import FileDiff, PullRequest, ReviewComment, ReviewDraft


def _pr(files: list[FileDiff] | None = None) -> PullRequest:
    return PullRequest(
        number=42,
        owner="acme",
        repo="app",
        head_sha="deadbeef",
        title="Feature",
        body=None,
        files=files or [],
    )


def test_review_and_post_skips_when_pr_has_no_reviewable_files():
    gh = MagicMock()
    gh.get_pull_request.return_value = _pr(files=[])

    result = review_and_post(gh, MagicMock(), "acme", "app", 42)

    assert result == {"pull_number": 42, "status": "skipped"}
    gh.create_review.assert_not_called()


@patch("src.pipeline.review_pull_request")
def test_review_and_post_places_only_comments_on_commentable_lines_inline(
    mock_review,
):
    patch_text = "\n".join(["@@ -1,2 +1,3 @@", " context", "+added"])
    pr = _pr(files=[FileDiff(filename="src/a.py", patch=patch_text)])
    draft = ReviewDraft(
        summary="Review.",
        verdict="COMMENT",
        comments=[
            ReviewComment(
                path="src/a.py",
                line=1,
                severity="minor",
                category="style",
                message="Inline ok",
                suggested_fix=None,
            ),
            ReviewComment(
                path="src/a.py",
                line=99,
                severity="major",
                category="bug",
                message="Line not in patch",
                suggested_fix=None,
            ),
        ],
    )
    mock_review.return_value = draft

    gh = MagicMock()
    gh.get_pull_request.return_value = pr
    response = MagicMock(ok=True, status_code=201, text="")
    gh.create_review.return_value = response

    result = review_and_post(gh, MagicMock(), "acme", "app", 42)

    payload = gh.create_review.call_args.args[3]
    assert len(payload["comments"]) == 1
    assert payload["comments"][0]["line"] == 1
    assert "### Other findings" in payload["body"]
    assert "Line not in patch" in payload["body"]
    assert result is response
    assert result.ok is True
    assert result.status_code == 201


@patch("src.pipeline.review_pull_request")
def test_review_and_post_returns_status_when_github_rejects_review(mock_review):
    pr = _pr(files=[FileDiff(filename="f.py", patch="@@ -1 +1 @@\n+line")])
    mock_review.return_value = ReviewDraft(
        summary="Done.",
        verdict="COMMENT",
        comments=[
            ReviewComment(
                path="f.py",
                line=1,
                severity="nit",
                category="test",
                message="Note",
                suggested_fix=None,
            )
        ],
    )

    gh = MagicMock()
    gh.get_pull_request.return_value = pr
    gh.create_review.return_value = MagicMock(ok=False, status_code=422, text="error")

    result = review_and_post(gh, MagicMock(), "acme", "app", 7)

    assert result.ok is False
    assert result.status_code == 422
    assert result.text == "error"
    assert len(gh.create_review.call_args.args[3]["comments"]) == 1