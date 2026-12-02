from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field


class Repo(BaseModel):
    name: str


class BaseRef(BaseModel):
    repo: Repo


class HeadRef(BaseModel):
    sha: str


class User(BaseModel):
    login: str


class PullRequestEvent(BaseModel):
    number: int
    user: User
    base: BaseRef
    head: HeadRef


class GithubWebhook(BaseModel):
    action: str
    pull_request: PullRequestEvent | None = None

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "action": "ready_for_review",
                    "pull_request": {
                        "number": 42,
                        "user": {"login": "octocat"},
                        "base": {"repo": {"name": "Hello-World"}},
                        "head": {"sha": "abc123"},
                    },
                }
            ]
        }
    )


class FailureResponse(BaseModel):
    message: Annotated[str, Field(description="The message of the response")]


class ReviewResponse(BaseModel):
    message: Annotated[str, Field(description="The message of the response")]
    commit_id: Annotated[str, Field(description="The commit id of the response")]
    state: Annotated[str, Field(description="The state of the PR review")]
    user: Annotated[str, Field(description="The user of the PR review")]
    comments: Annotated[str, Field(description="The comments of the PR review")]
    pull_request_url: Annotated[str, Field(description="The URL of the PR review")]
