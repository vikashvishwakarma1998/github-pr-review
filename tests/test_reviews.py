from unittest.mock import MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.deps import get_github_client, get_llm
from src.api.routes.reviews import router

_IGNORED = "Action is not ready_for_review or pull_request is not found"
_SUCCESS = "Pull request reviewed successfully"


def _pull_request(**overrides):
    pull_request = {
        "number": 42,
        "user": {"login": "octocat"},
        "base": {"repo": {"name": "Hello-World"}},
        "head": {"sha": "abc123"},
    }
    pull_request.update(overrides)
    return pull_request


def _event(action="ready_for_review", pull_request=None, **extra):
    if pull_request is None and "pull_request" not in extra:
        pull_request = _pull_request()
    event = {"action": action, **extra}
    if pull_request is not None:
        event["pull_request"] = pull_request
    return event


def _github_review(*, ok=True, text="", body="Looks fine"):
    response = MagicMock()
    response.ok = ok
    response.text = text
    response.json.return_value = {
        "commit_id": "abc123",
        "state": "COMMENTED",
        "user": {"login": "reviewer-bot"},
        "body": body,
        "pull_request_url": "https://api.github.com/repos/octocat/Hello-World/pulls/42",
    }
    return response


@pytest.fixture
def gh():
    return MagicMock()


@pytest.fixture
def llm():
    return MagicMock()


@pytest.fixture
def review_and_post():
    with patch("src.api.routes.reviews.review_and_post") as mock:
        yield mock


@pytest.fixture
def client(gh, llm):
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_github_client] = lambda: gh
    app.dependency_overrides[get_llm] = lambda: llm
    return TestClient(app, raise_server_exceptions=False)


def test_ready_for_review_reviews_the_author_repo_and_number(
    client, review_and_post, gh, llm
):
    review_and_post.return_value = _github_review()

    response = client.post("/reviews", json=_event())

    assert response.status_code == 200
    review_and_post.assert_called_once_with(gh, llm, "octocat", "Hello-World", 42)


def test_ready_for_review_returns_the_posted_review(client, review_and_post):
    review_and_post.return_value = _github_review(body="Ship it")

    response = client.post("/reviews", json=_event())

    assert response.status_code == 200
    assert response.json() == {
        "message": _SUCCESS,
        "commit_id": "abc123",
        "state": "COMMENTED",
        "user": "reviewer-bot",
        "comments": "Ship it",
        "pull_request_url": "https://api.github.com/repos/octocat/Hello-World/pulls/42",
    }


@pytest.mark.parametrize("body", [None, ""])
def test_blank_review_body_returns_empty_comments(client, review_and_post, body):
    review_and_post.return_value = _github_review(body=body)

    response = client.post("/reviews", json=_event())

    assert response.status_code == 200
    assert response.json()["comments"] == ""
    assert response.json()["message"] == _SUCCESS


def test_extra_webhook_fields_still_review(client, review_and_post, gh, llm):
    review_and_post.return_value = _github_review()
    event = _event(
        zen="Keep it logically awesome.",
        repository={"name": "not-the-base-repo"},
        sender={"login": "someone-else"},
    )

    response = client.post("/reviews", json=event)

    assert response.status_code == 200
    review_and_post.assert_called_once_with(gh, llm, "octocat", "Hello-World", 42)


def test_second_delivery_reviews_again(client, review_and_post):
    review_and_post.return_value = _github_review()

    first = client.post("/reviews", json=_event())
    second = client.post("/reviews", json=_event())

    assert first.status_code == 200
    assert second.status_code == 200
    assert review_and_post.call_count == 2


def test_accepted_delivery_logs_owner_repo_number_and_sha(
    client, review_and_post, caplog
):
    review_and_post.return_value = _github_review()

    with caplog.at_level("INFO"):
        response = client.post("/reviews", json=_event())

    assert response.status_code == 200
    assert "owner: octocat" in caplog.text
    assert "repo: Hello-World" in caplog.text
    assert "pr_number: 42" in caplog.text
    assert "head_sha: abc123" in caplog.text


@pytest.mark.parametrize(
    "action",
    ["opened", "synchronize", "closed", "Ready_for_review", ""],
)
def test_other_actions_do_not_review(client, review_and_post, action):
    response = client.post("/reviews", json=_event(action=action))

    assert response.status_code == 200
    assert response.json() == {"message": _IGNORED}
    review_and_post.assert_not_called()


def test_ready_for_review_without_pull_request_does_not_review(client, review_and_post):
    response = client.post(
        "/reviews",
        json={"action": "ready_for_review", "pull_request": None},
    )

    assert response.status_code == 200
    assert response.json() == {"message": _IGNORED}
    review_and_post.assert_not_called()


def test_rejected_github_review_returns_failure_message(client, review_and_post):
    review_and_post.return_value = _github_review(ok=False, text="Validation Failed")

    response = client.post("/reviews", json=_event())

    assert response.status_code == 200
    assert response.json() == {
        "message": "Failed to review pull request: Validation Failed"
    }


def test_skipped_review_returns_failure(client, review_and_post):
    review_and_post.return_value = {"pull_number": 42, "status": "skipped"}

    response = client.post("/reviews", json=_event())

    assert response.status_code == 200
    assert response.json()["message"] != _SUCCESS
    review_and_post.assert_called_once()


def test_pipeline_error_returns_500(client, review_and_post):
    review_and_post.side_effect = RuntimeError("github down")

    response = client.post("/reviews", json=_event())

    assert response.status_code == 500
    review_and_post.assert_called_once()
    assert _SUCCESS not in response.text


def test_incomplete_github_review_json_returns_500(client, review_and_post):
    response = _github_review()
    response.json.return_value = {"state": "COMMENTED"}
    review_and_post.return_value = response

    result = client.post("/reviews", json=_event())

    assert result.status_code == 500
    review_and_post.assert_called_once()
    assert _SUCCESS not in result.text


def test_non_json_body_is_rejected(client, review_and_post):
    response = client.post(
        "/reviews",
        content=b"not-json",
        headers={"content-type": "application/json"},
    )

    assert response.status_code == 422
    review_and_post.assert_not_called()


def test_missing_action_is_rejected(client, review_and_post):
    response = client.post("/reviews", json={"pull_request": _pull_request()})

    assert response.status_code == 422
    review_and_post.assert_not_called()


def test_numeric_string_pull_request_number_is_passed_as_an_int(
    client, review_and_post, gh, llm
):
    review_and_post.return_value = _github_review()

    response = client.post(
        "/reviews",
        json=_event(pull_request=_pull_request(number="42")),
    )

    assert response.status_code == 200
    review_and_post.assert_called_once_with(gh, llm, "octocat", "Hello-World", 42)


@pytest.mark.parametrize(
    "pull_request",
    [
        {
            "number": 42,
            "base": {"repo": {"name": "Hello-World"}},
            "head": {"sha": "abc123"},
        },
        {
            "number": 42,
            "user": {},
            "base": {"repo": {"name": "Hello-World"}},
            "head": {"sha": "abc123"},
        },
        {"number": 42, "user": {"login": "octocat"}, "head": {"sha": "abc123"}},
        {
            "number": 42,
            "user": {"login": "octocat"},
            "base": {"repo": {}},
            "head": {"sha": "abc123"},
        },
        {
            "number": 42,
            "user": {"login": "octocat"},
            "base": {"repo": {"name": "Hello-World"}},
        },
        {
            "number": 42,
            "user": {"login": "octocat"},
            "base": {"repo": {"name": "Hello-World"}},
            "head": {},
        },
    ],
)
def test_incomplete_pull_request_is_rejected(client, review_and_post, pull_request):
    response = client.post("/reviews", json=_event(pull_request=pull_request))

    assert response.status_code == 422
    review_and_post.assert_not_called()
