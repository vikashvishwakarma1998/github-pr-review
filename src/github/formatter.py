from src.schema import ReviewComment, ReviewDraft

SEVERITY_ICON = {"critical": "🔴", "major": "🟠", "minor": "🟡", "nit": "⚪"}


def _summary_body(review: ReviewDraft) -> str:
    lines = [
        "## 🤖 Automated Code Review",
        "",
        f"**Verdict:** `{review.verdict}`",
        "",
        "### Summary",
        review.summary.strip(),
    ]
    if review.comments:
        lines += [
            "",
            "### Findings",
            "",
            "| Severity | Category | File | Line |",
            "|---|---|---|---|",
        ]
        for c in review.comments:
            lines.append(
                f"| {SEVERITY_ICON[c.severity]} {c.severity} | {c.category} | `{c.path}` | {c.line} |"
            )
    return "\n".join(lines)


def _inline_body(c: ReviewComment) -> str:
    body = f"**{SEVERITY_ICON[c.severity]} {c.severity.upper()} · {c.category}**\n\n{c.message}"
    if c.suggested_fix:
        body += f"\n\n```suggestion\n{c.suggested_fix}\n```"
    return body


def build_review_payload(draft: ReviewDraft, commit_id: str) -> dict:
    return {
        "commit_id": commit_id,
        "body": _summary_body(draft),
        "event": "COMMENT",
        "comments": [
            {"path": c.path, "line": c.line, "side": "RIGHT", "body": _inline_body(c)}
            for c in draft.comments
        ],
    }
