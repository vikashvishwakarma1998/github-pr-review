from src.github.formatter import build_review_payload
from src.schema import ReviewComment, ReviewDraft


def _comment(**overrides) -> ReviewComment:
    base = dict(
        path="src/foo.py",
        line=10,
        severity="major",
        category="bug",
        message="Possible null dereference",
        suggested_fix=None,
    )
    base.update(overrides)
    return ReviewComment(**base)


def test_build_review_payload_includes_commit_id_and_github_fields():
    draft = ReviewDraft(summary="Looks good overall.", verdict="APPROVE", comments=[])

    payload = build_review_payload(draft, "abc123")

    assert payload["commit_id"] == "abc123"
    assert payload["event"] == "COMMENT"
    assert payload["comments"] == []
    assert "**Verdict:** `APPROVE`" in payload["body"]
    assert "### Summary" in payload["body"]
    assert "Looks good overall." in payload["body"]
    assert "### Findings" not in payload["body"]


def test_build_review_payload_summary_table_lists_inline_comments():
    draft = ReviewDraft(
        summary="Issues found.",
        verdict="REQUEST_CHANGES",
        comments=[
            _comment(severity="critical", category="security", path="a.py", line=3),
            _comment(severity="nit", category="style", path="b.py", line=7),
        ],
    )

    body = build_review_payload(draft, "sha")["body"]

    assert "### Findings" in body
    assert "`a.py`" in body and "| 3 |" in body
    assert "`b.py`" in body and "| 7 |" in body


def test_build_review_payload_inline_comment_includes_suggestion_block():
    draft = ReviewDraft(
        summary="Fix needed.",
        verdict="COMMENT",
        comments=[_comment(suggested_fix="return None")],
    )

    inline = build_review_payload(draft, "sha")["comments"][0]

    assert inline == {
        "path": "src/foo.py",
        "line": 10,
        "side": "RIGHT",
        "body": (
            "**🟠 MAJOR · bug**\n\n"
            "Possible null dereference\n\n"
            "```suggestion\n"
            "return None\n"
            "```"
        ),
    }


def test_build_review_payload_inline_comment_omits_suggestion_when_absent():
    draft = ReviewDraft(
        summary="Note.",
        verdict="COMMENT",
        comments=[_comment(suggested_fix=None)],
    )

    body = build_review_payload(draft, "sha")["comments"][0]["body"]

    assert "```suggestion" not in body
    assert "Possible null dereference" in body