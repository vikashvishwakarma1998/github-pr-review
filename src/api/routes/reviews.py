import logging
from typing import Annotated

from fastapi import APIRouter
from pydantic import Field

from src.api.deps import GithubClientDep, LLMDep
from src.api.schemas import FailureResponse, GithubWebhook, ReviewResponse
from src.pipeline import review_and_post

router = APIRouter(prefix="/reviews", tags=["Reviews"])

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s"
)


@router.post("", response_model=ReviewResponse | FailureResponse)
async def get_reviews(
    request: GithubWebhook,
    gh: Annotated[
        GithubClientDep,
        Field(description="The GitHub client dependency for the request"),
    ],
    llm: Annotated[
        LLMDep,
        Field(description="The LLM dependency for the request"),
    ],
):
    data = await request.json()

    if data.get("action") != "ready_for_review" or data.get("pull_request") is None:
        return FailureResponse(
            message="Action is not ready_for_review or pull_request is not found"
        )

    pull_request = data.get("pull_request")
    pr_number = pull_request["number"]

    owner = pull_request["user"]["login"]
    repo = pull_request["base"]["repo"]["name"]
    head_sha = pull_request["head"]["sha"]

    logging.info(
        f"owner: {owner}, pr_number: {pr_number}, repo: {repo}, head_sha: {head_sha}"
    )

    result = review_and_post(gh, llm, owner, repo, pr_number)

    if not result.ok:
        return FailureResponse(message=f"Failed to review pull request: {result.text}")
    else:
        result = result.json()
        return ReviewResponse(
            message="Pull request reviewed successfully",
            commit_id=result["commit_id"],
            state=result["state"],
            user=result["user"]["login"],
            comments=result["body"] or "",
            pull_request_url=result["pull_request_url"],
        )
