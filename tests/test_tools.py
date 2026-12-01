from unittest.mock import MagicMock

import pytest
import requests

from src.agents.tools import MAX_CHARS, build_review_tools
from src.schema import PullRequest


def _pr() -> PullRequest:
    return PullRequest(
        number=1,
        owner="acme",
        repo="app",
        head_sha="beef",
        title="T",
        body=None,
        files=[],
    )


def _tool_named(tools, name: str):
    return next(t for t in tools if t.name == name)


@pytest.fixture
def tools():
    gh = MagicMock()
    built = build_review_tools(gh, _pr())
    return gh, built


def test_read_file_returns_numbered_slice(tools):
    gh, built = tools
    gh.get_file_text.return_value = "alpha\nbeta\ngamma\n"

    out = _tool_named(built, "read_file").invoke(
        {"path": "src/x.py", "start_line": 2, "end_line": 3}
    )

    assert out == "2: beta\n3: gamma"
    gh.get_file_text.assert_called_once_with("acme", "app", "src/x.py", "beef")


def test_read_file_reports_http_errors(tools):
    gh, built = tools
    err = requests.HTTPError()
    err.response = MagicMock(status_code=404)
    gh.get_file_text.side_effect = err

    out = _tool_named(built, "read_file").invoke({"path": "missing.py"})

    assert out == "error: could not read missing.py: 404"


def test_search_code_joins_paths_or_reports_no_matches(tools):
    gh, built = tools
    search = _tool_named(built, "search_code")

    gh.search_code.return_value = [{"path": "a.py"}, {"path": "b.py"}]
    assert search.invoke({"query": "foo"}) == "a.py\nb.py"

    gh.search_code.return_value = []
    assert search.invoke({"query": "nope"}) == "no matches"


def test_search_code_reports_http_errors(tools):
    gh, built = tools
    err = requests.HTTPError()
    err.response = MagicMock(status_code=403)
    gh.search_code.side_effect = err

    out = _tool_named(built, "search_code").invoke({"query": "x"})

    assert out == "error: search failed: 403"


def test_list_files_filters_by_prefix_and_truncates(tools):
    gh, built = tools
    gh.list_tree.return_value = ["tests/a.py", "src/b.py", "tests/c.py"]

    assert (
        _tool_named(built, "list_files").invoke({"prefix": "tests/"})
        == "tests/a.py\ntests/c.py"
    )

    gh.list_tree.return_value = []
    assert _tool_named(built, "list_files").invoke({"prefix": ""}) == "no files"

    long_paths = [f"path/{i}.py" for i in range(5000)]
    gh.list_tree.return_value = long_paths
    clipped = _tool_named(built, "list_files").invoke({"prefix": ""})
    assert len(clipped) > MAX_CHARS
    assert clipped.endswith("\n...[truncated]")


def test_get_ci_status_formats_runs_or_empty_message(tools):
    gh, built = tools
    gh.get_check_runs.return_value = [
        {"name": "unit", "status": "completed", "conclusion": "success"},
        {"name": "lint", "status": "in_progress", "conclusion": None},
    ]

    assert (
        _tool_named(built, "get_ci_status").invoke({})
        == "unit: completed/success\nlint: in_progress/None"
    )

    gh.get_check_runs.return_value = []
    assert _tool_named(built, "get_ci_status").invoke({}) == "no checks"