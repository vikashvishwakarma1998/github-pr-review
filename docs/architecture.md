# Technical guide

How the reviewer is started, how a GitHub webhook becomes a review, and what each module does. Install and run steps are in the [README](../README.md).

## Entry points

| Command | What runs |
|---|---|
| `uv run start` | FastAPI server from the `start` script in `pyproject.toml` |
| `uv run main.py <owner> <repo> [pull_number]` | CLI review, one pull request or every open pull request |

`pyproject.toml` declares the server command and the package layout uv needs to install it:

```toml
[project.scripts]
start = "src.api.app:start"

[build-system]
requires = ["uv_build>=0.11.6,<0.12"]
build-backend = "uv_build"

[tool.uv.build-backend]
module-name = "src"
module-root = ""
```

`start` imports `start` from `src.api.app` and calls it. That function runs Uvicorn on `src.api.app:app` at `127.0.0.1:8000` with reload. `module-name = "src"` and `module-root = ""` install the existing `src` directory as the importable package.

## Webhook

`POST /reviews` is the repository webhook handler in `src/api/routes/reviews.py`.

1. FastAPI injects one cached `GithubClient` and one cached model client from `src/api/deps.py`. Both are built on first use and reused for later deliveries.
2. The handler keeps the delivery only when `action` is `ready_for_review` and `pull_request` is present.
3. It reads `number`, `user.login` (owner), `base.repo.name` (repository), and `head.sha` from that object.
4. It calls `review_and_post(gh, llm, owner, repo, number)`.
5. A successful GitHub response returns `{"message":"Pull request reviewed successfully"}`. Any other response returns `{"message":"Failed to review pull request"}`.

The owner value is the pull request author's login. The review is posted with `GITHUB_TOKEN`, not with credentials from the webhook.

## Review path

The webhook and the CLI both end in `review_and_post()`. The agent only returns a `ReviewDraft`. Posting to GitHub stays in the pipeline.

```mermaid
flowchart TD
    WH["POST /reviews<br/>ready_for_review"] --> D["deps: GithubClient, LLM"]
    CLI["main.py"] --> P["pipeline.review_and_post()"]
    D --> P
    P --> GH["GithubClient.get_pull_request()"]
    GH --> AG["reviewer.review_pull_request()"]
    AG --> V["diff.commentable_lines()"]
    V --> F["formatter.build_review_payload()"]
    F --> POST["GithubClient.create_review()"]
```

1. **Fetch.** Load the pull request and its files. Drop removed files, files with no patch, and names ending in `.lock`, `package-lock.json`, `.min.js`, `.min.css`, or `.svg`. If nothing remains, return `{"pull_number", "status": "skipped"}` and do not call the model.
2. **Review.** The LangChain agent gets the title, description, and patches. It may call `read_file`, `search_code`, `list_files`, and `get_ci_status`. Those tools are read-only and pinned to this repository and head commit. The agent returns a `ReviewDraft`.
3. **Validate.** Comments on a line inside the diff stay inline. Other comments are appended to the summary under **Other findings**.
4. **Post.** The payload is sent with `event: "COMMENT"`. The function returns GitHub's response.

Tool output is cut at 8,000 characters. The prompt asks for about 8 tool calls and treats the pull request text and tool output as untrusted.

## Layout

```
.
├── main.py                     # CLI
├── pyproject.toml              # dependencies and the start script
├── src/
│   ├── api/
│   │   ├── app.py              # FastAPI app and start()
│   │   ├── deps.py             # cached GithubClient and LLM
│   │   └── routes/reviews.py   # POST /reviews webhook
│   ├── pipeline.py             # review_and_post()
│   ├── config.py               # token, endpoint, request headers
│   ├── schema.py               # PullRequest, ReviewDraft, ReviewComment
│   ├── agents/tools.py
│   ├── github/                 # client, diff lines, review payload
│   └── review/                 # prompt and reviewer
└── tests/
```

## Models

`ReviewDraft` is the model's output: `summary`, `verdict` (`APPROVE`, `REQUEST_CHANGES`, or `COMMENT`), and `comments`. Each comment has `path`, `line`, `severity` (`critical`, `major`, `minor`, `nit`), `category` (`bug`, `security`, `performance`, `style`, `test`), `message`, and an optional `suggested_fix`.

The verdict is written into the summary. The posted event is always `COMMENT`, so the review does not approve or block the pull request.

## Limits

- Only `ready_for_review` starts a review. Opening, synchronizing, or closing a pull request does not.
- GitHub must be able to reach `https://<public-host>/reviews`. The server itself binds to `127.0.0.1:8000`.
- The webhook signature is not checked.
- A failed or skipped review is not retried, and a second delivery posts a second review.
- `search_code` searches the default branch. The other tools read the head commit.
- `GITHUB_ENDPOINT` has no default. The client fails if it is unset.
