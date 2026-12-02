import logging

import requests
from langchain.tools import tool

from src.github.client import GithubClient
from src.schema import PullRequest

log = logging.getLogger(__name__)
MAX_CHARS = 8000


def _clip(text: str) -> str:
    return text if len(text) <= MAX_CHARS else text[:MAX_CHARS] + "\n...[truncated]"


def build_review_tools(gh: GithubClient, pr: PullRequest) -> list:

    owner, repo, ref = pr.owner, pr.repo, pr.head_sha

    @tool
    def read_file(path: str, start_line: int = 1, end_line: int = 200) -> str:
        """Read lines of a file at the PR's head commit. Use this to see the full
        function or surrounding code for a changed hunk. Lines are 1-indexed."""
        try:
            lines = gh.get_file_text(owner, repo, path, ref).splitlines()
        except requests.HTTPError as e:
            return f"error: could not read {path}: {e.response.status_code}"

        chunk = lines[max(start_line - 1, 0) : end_line]
        numbered = [
            f"{i}: {line}" for i, line in enumerate(chunk, start=max(start_line, 1))
        ]
        return _clip("\n".join(numbered))

    @tool
    def search_code(query: str) -> str:
        """Search the repository's default branch for a symbol or text, e.g. a
        function name, to find its callers or definition. Returns matching file paths."""
        try:
            items = gh.search_code(owner, repo, query)
        except requests.HTTPError as e:
            return f"error: search failed: {e.response.status_code}"
        return "\n".join(i["path"] for i in items) or "no matches"

    @tool
    def list_files(prefix: str = "") -> str:
        """List file paths in the repo at the PR's head commit, optionally filtered
        by a path prefix such as 'tests/'. Use it to check whether tests exist."""
        try:
            paths = [p for p in gh.list_tree(owner, repo, ref) if p.startswith(prefix)]
        except requests.HTTPError as e:
            return f"error: could not list files: {e.response.status_code}"
        return _clip("\n".join(paths)) or "no files"

    @tool
    def get_ci_status() -> str:
        """Get the CI check results (name, status, conclusion) for the PR's head commit."""
        log.info("tool called: get_ci_status ref=%s", ref)
        try:
            runs = gh.get_check_runs(owner, repo, ref)
        except requests.HTTPError as e:
            return f"error: CI check failed: {e.response.status_code}"
        return (
            "\n".join(f"{c['name']}: {c['status']}/{c['conclusion']}" for c in runs)
            or "no checks"
        )

    return [read_file, search_code, list_files, get_ci_status]
