import logging

from fastapi import APIRouter, Request

from src.api.deps import GithubClientDep, LLMDep
from src.pipeline import review_and_post

router = APIRouter(prefix="/reviews", tags=["Reviews"])

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s"
)


@router.post("")
async def get_reviews(
    request: Request,
    gh: GithubClientDep,
    llm: LLMDep,
):
    data = await request.json()

    if data.get("action") != "ready_for_review" or data.get("pull_request") is None:
        return {"message": "Invalid request"}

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
        return {"message": "Failed to review pull request"}
    else:
        return {"message": "Pull request reviewed successfully"}
