import logging

from src.github.client import GithubClient
from src.github.diff import commentable_lines
from src.github.formatter import build_review_payload
from src.review.reviewer import review_pull_request
from src.schema import ReviewComment

log = logging.getLogger(__name__)


def review_and_post(gh: GithubClient, llm, owner: str, repo: str, number: int) -> dict:
    pr = gh.get_pull_request(owner, repo, number)
    if not pr.files:
        log.info("skipping %s/%s#%s: no reviewable files", owner, repo, number)
        return {"pull_number": number, "status": "skipped"}

    draft = review_pull_request(llm, gh, pr)
    valid_lines = {f.filename: commentable_lines(f.patch) for f in pr.files}
    inline: list[ReviewComment] = []
    unplaced: list[ReviewComment] = []

    for comment in draft.comments:
        (
            inline if comment.line in valid_lines.get(comment.path, set()) else unplaced
        ).append(comment)

    payload = build_review_payload(
        draft.model_copy(update={"comments": inline}), pr.head_sha
    )

    if unplaced:
        payload["body"] += "\n\n### Other findings\n" + "\n".join(
            f"- `{c.path}` (around line {c.line}): {c.message}" for c in unplaced
        )

    resp = gh.create_review(owner, repo, number, payload)

    return resp

    # if not resp.ok:
    #     return {
    #         "pull_number": number,
    #         "status": resp.status_code,
    #         "inline": len(inline),
    #         "unplaced": len(unplaced),
    #     }
    #     log.error(
    #         "review post failed for %s/%s#%s: %s %s",
    #         owner,
    #         repo,
    #         number,
    #         resp.status_code,
    #         resp.text,
    #     )

    # return {
    #     "pull_number": number,
    #     "status": resp.status_code,
    #     "inline": len(inline),
    #     "unplaced": len(unplaced),
    # }
