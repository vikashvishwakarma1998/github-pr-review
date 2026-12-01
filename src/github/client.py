import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from src.config import headers, url
from src.schema import FileDiff, PullRequest

SKIP_SUFFIXES = (".lock", "package-lock.json", ".min.js", ".min.css", ".svg")


class GithubClient:
    def __init__(self, base_url: str = url, timeout: float = 30):
        self.base_url = base_url
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update(headers)
        retry = Retry(
            total=3,
            backoff_factor=1,
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=("GET",),
            respect_retry_after_header=True,
        )

        self.session.mount("https://", HTTPAdapter(max_retries=retry))

    def _get(self, path: str, params: dict | None = None):
        res = self.session.get(
            f"{self.base_url}{path}", params=params, timeout=self.timeout
        )
        res.raise_for_status()
        return res.json()

    def _paginate(self, path: str, params: dict | None = None):
        next_url = f"{self.base_url}{path}"
        params = {"per_page": 30, **(params or {})}

        while next_url:
            res = self.session.get(next_url, params=params, timeout=self.timeout)
            res.raise_for_status()
            yield from res.json()
            next_url = res.links.get("next", {}).get("url")
            params = None

    def list_open_pull_request(self, owner: str, repo: str) -> list[int]:
        return [
            p["number"]
            for p in self._paginate(f"/repos/{owner}/{repo}/pulls", {"state": "open"})
        ]

    def get_pull_request(self, owner: str, repo: str, number: int) -> PullRequest:
        pr_data = self._get(f"/repos/{owner}/{repo}/pulls/{number}")
        files = [
            FileDiff(filename=f["filename"], patch=f["patch"])
            for f in self._paginate(f"/repos/{owner}/{repo}/pulls/{number}/files")
            if f.get("patch")
            and f["status"] != "removed"
            and not f["filename"].endswith(SKIP_SUFFIXES)
        ]

        return PullRequest(
            owner=owner,
            repo=repo,
            number=number,
            head_sha=pr_data["head"]["sha"],
            title=pr_data["title"],
            body=pr_data.get("body"),
            files=files,
        )

    def create_review(
        self, owner: str, repo: str, number: int, payload: dict
    ) -> requests.Response:
        return self.session.post(
            f"{self.base_url}/repos/{owner}/{repo}/pulls/{number}/reviews",
            json=payload,
            timeout=self.timeout,
        )

    def get_file_text(self, owner: str, repo: str, path: str, ref: str) -> str:
        res = self.session.get(
            f"{self.base_url}/repos/{owner}/{repo}/contents/{path}",
            params={"ref": ref},
            headers={"Accept": "application/vnd.github.raw+json"},
            timeout=self.timeout,
        )
        res.raise_for_status()
        return res.text

    def search_code(self, owner: str, repo: str, query: str) -> list[dict]:
        data = self._get(
            "/search/code", {"q": f"{query} repo:{owner}/{repo}", "per_page": 20}
        )
        return data["items"]

    def list_tree(self, owner: str, repo: str, ref: str) -> list[str]:
        data = self._get(f"/repos/{owner}/{repo}/git/trees/{ref}", {"recursive": "1"})
        return [e["path"] for e in data["tree"] if e["type"] == "blob"]

    def get_check_runs(self, owner: str, repo: str, ref: str) -> list[dict]:
        data = self._get(f"/repos/{owner}/{repo}/commits/{ref}/check-runs")
        return data["check_runs"]
