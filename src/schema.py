from typing import Literal

from pydantic import BaseModel


class FileDiff(BaseModel):
    filename: str
    patch: str


class PullRequest(BaseModel):
    number: int
    repo: str
    owner: str
    head_sha: str
    title: str
    body: str | None = None
    files: list[FileDiff]


class ReviewComment(BaseModel):
    path: str
    line: int
    severity: Literal["critical", "major", "minor", "nit"]
    category: Literal["bug", "security", "performance", "style", "test"]
    message: str
    suggested_fix: str | None


class ReviewDraft(BaseModel):
    summary: str
    verdict: Literal["APPROVE", "REQUEST_CHANGES", "COMMENT"]
    comments: list[ReviewComment]
