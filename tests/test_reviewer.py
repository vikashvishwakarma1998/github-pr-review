from unittest.mock import MagicMock, patch

from src.review.reviewer import (
    _render_pull_request,
    build_llm,
    build_reviewer,
    review_pull_request,
)
from src.schema import FileDiff, PullRequest, ReviewDraft


def _pr(*, body: str | None = "Desc", files: list[FileDiff] | None = None) -> PullRequest:
    return PullRequest(
        number=99,
        owner="acme",
        repo="app",
        head_sha="sha",
        title="Add feature",
        body=body,
        files=files or [],
    )


def test_render_pull_request_includes_header_and_description():
    text = _render_pull_request(_pr(body="Author notes"))

    assert text.startswith("Pull request #99: Add feature")
    assert "<pr_description>" in text
    assert "Author notes" in text
    assert "</pr_description>" in text


def test_render_pull_request_uses_placeholder_when_body_is_none():
    text = _render_pull_request(_pr(body=None))

    assert "<pr_description>\n(none)\n</pr_description>" in text


def test_render_pull_request_wraps_each_changed_file():
    pr = _pr(
        files=[
            FileDiff(filename="src/a.py", patch="@@ +1 @@\n+add"),
            FileDiff(filename="lib/b.py", patch="@@ +2 @@\n+more"),
        ]
    )

    text = _render_pull_request(pr)

    assert '<file path="src/a.py">' in text
    assert "@@ +1 @@\n+add" in text
    assert "</file>" in text
    assert '<file path="lib/b.py">' in text
    assert "@@ +2 @@\n+more" in text


@patch("src.review.reviewer.create_agent")
def test_review_pull_request_returns_agent_structured_response(mock_create_agent):
    pr = _pr(files=[FileDiff(filename="x.py", patch="+change")])
    draft = ReviewDraft(summary="OK.", verdict="APPROVE", comments=[])
    agent = MagicMock()
    agent.invoke.return_value = {"structured_response": draft}
    mock_create_agent.return_value = agent

    out = review_pull_request(MagicMock(), MagicMock(), pr)

    assert out is draft
    mock_create_agent.assert_called_once()
    invoke_args = agent.invoke.call_args.args[0]
    user_message = invoke_args["messages"][0]["content"]
    assert "Pull request #99" in user_message
    assert '<file path="x.py">' in user_message


@patch("src.review.reviewer.ChatOpenAI")
def test_build_llm_configures_model_timeout_and_retries(mock_chat):
    instance = mock_chat.return_value

    result = build_llm("custom-model")

    mock_chat.assert_called_once_with(model="custom-model", timeout=120, max_retries=2)
    assert result is instance


@patch("src.review.reviewer.ChatOpenAI")
def test_build_reviewer_requests_strict_structured_output(mock_chat):
    llm = mock_chat.return_value
    structured = MagicMock()
    llm.with_structured_output.return_value = structured

    result = build_reviewer("review-model")

    mock_chat.assert_called_once_with(
        model="review-model", timeout=120, max_retries=2
    )
    llm.with_structured_output.assert_called_once_with(
        ReviewDraft, method="json_schema", strict=True
    )
    assert result is structured