from unittest.mock import MagicMock

import pytest
import requests

from src.github.client import GithubClient
from src.schema import FileDiff, PullRequest


@pytest.fixture
def gh():
    client = GithubClient(base_url="https://api.example.com")
    client.session = MagicMock()
    return client


def _json_response(data, *, links=None, text=""):
    res = MagicMock()
    res.json.return_value = data
    res.links = links or {}
    res.raise_for_status = MagicMock()
    res.text = text
    return res


def test_get_pull_request_maps_metadata_and_keeps_reviewable_files(gh):
    gh.session.get.side_effect = [
        _json_response(
            {
                "head": {"sha": "abc"},
                "title": "Fix bug",
                "body": "Details",
            }
        ),
        _json_response(
            [
                {
                    "filename": "src/main.py",
                    "patch": "@@ +1 @@\n+code",
                    "status": "modified",
                },
                {"filename": "gone.py", "patch": "x", "status": "removed"},
                {"filename": "src/main.py", "status": "modified"},
                {"filename": "package-lock.json", "patch": "{}", "status": "modified"},
                {"filename": "bundle.min.js", "patch": "x", "status": "added"},
            ]
        ),
    ]

    pr = gh.get_pull_request("acme", "app", 7)

    assert pr == PullRequest(
        owner="acme",
        repo="app",
        number=7,
        head_sha="abc",
        title="Fix bug",
        body="Details",
        files=[FileDiff(filename="src/main.py", patch="@@ +1 @@\n+code")],
    )
    gh.session.get.assert_any_call(
        "https://api.example.com/repos/acme/app/pulls/7/files",
        params={"per_page": 30},
        timeout=30,
    )


def test_get_pull_request_follows_pagination_for_files(gh):
    gh.session.get.side_effect = [
        _json_response({"head": {"sha": "s"}, "title": "T", "body": None}),
        _json_response(
            [
                {
                    "filename": "a.py",
                    "patch": "p1",
                    "status": "modified",
                }
            ],
            links={"next": {"url": "https://api.example.com/page2"}},
        ),
        _json_response(
            [
                {
                    "filename": "b.py",
                    "patch": "p2",
                    "status": "modified",
                }
            ],
        ),
    ]

    pr = gh.get_pull_request("o", "r", 1)

    assert [f.filename for f in pr.files] == ["a.py", "b.py"]
    assert gh.session.get.call_count == 3


def test_list_open_pull_request_collects_numbers_across_pages(gh):
    gh.session.get.side_effect = [
        _json_response(
            [{"number": 1}, {"number": 2}],
            links={"next": {"url": "https://api.example.com/next"}},
        ),
        _json_response([{"number": 3}]),
    ]

    assert gh.list_open_pull_request("acme", "app") == [1, 2, 3]


def test_create_review_posts_payload_to_reviews_endpoint(gh):
    expected = MagicMock()
    gh.session.post.return_value = expected

    payload = {"body": "review", "event": "COMMENT"}
    out = gh.create_review("acme", "app", 9, payload)

    assert out is expected
    gh.session.post.assert_called_once_with(
        "https://api.example.com/repos/acme/app/pulls/9/reviews",
        json=payload,
        timeout=30,
    )


def test_get_file_text_returns_raw_body(gh):
    gh.session.get.return_value = _json_response({}, text="line one\nline two")

    text = gh.get_file_text("acme", "app", "README.md", "ref123")

    assert text == "line one\nline two"
    gh.session.get.assert_called_once_with(
        "https://api.example.com/repos/acme/app/contents/README.md",
        params={"ref": "ref123"},
        headers={"Accept": "application/vnd.github.raw+json"},
        timeout=30,
    )


def test_search_code_scopes_query_to_repository(gh):
    gh.session.get.return_value = _json_response(
        {"items": [{"path": "src/foo.py"}, {"path": "lib/foo.py"}]}
    )

    items = gh.search_code("acme", "app", "def foo")

    assert items == [{"path": "src/foo.py"}, {"path": "lib/foo.py"}]
    gh.session.get.assert_called_once_with(
        "https://api.example.com/search/code",
        params={"q": "def foo repo:acme/app", "per_page": 20},
        timeout=30,
    )


def test_list_tree_returns_blob_paths_only(gh):
    gh.session.get.return_value = _json_response(
        {
            "tree": [
                {"path": "src/a.py", "type": "blob"},
                {"path": "src", "type": "tree"},
            ]
        }
    )

    assert gh.list_tree("acme", "app", "sha") == ["src/a.py"]


def test_get_raises_when_github_returns_error(gh):
    bad = MagicMock()
    bad.raise_for_status.side_effect = requests.HTTPError("404")
    gh.session.get.return_value = bad

    with pytest.raises(requests.HTTPError):
        gh._get("/repos/acme/app/pulls/1")