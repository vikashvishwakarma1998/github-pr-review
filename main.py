import argparse
import logging

from dotenv import load_dotenv

load_dotenv()

from src.github.client import GithubClient
from src.pipeline import review_and_post
from src.review.reviewer import build_llm


def main():
    parser = argparse.ArgumentParser(description="AI pull request reviewer")
    parser.add_argument("owner")
    parser.add_argument("repo")
    parser.add_argument(
        "pull_number",
        type=int,
        nargs="?",
        help="Pull request number to review",
        default=None,
    )

    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s"
    )

    gh = GithubClient()
    llm = build_llm()
    numbers = (
        [args.pull_number]
        if args.pull_number
        else gh.list_open_pull_request(args.owner, args.repo)
    )

    for n in numbers:
        logging.info("result: %s", review_and_post(gh, llm, args.owner, args.repo, n))


if __name__ == "__main__":
    main()
