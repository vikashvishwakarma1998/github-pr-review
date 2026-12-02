# Technical guide

How the reviewer is started, how a GitHub webhook becomes a review, and what each module does. Install and run steps are in the [README](../README.md).

## Entry points

| Command | What runs |
|---|---|
| `uv run start` | FastAPI server from the `start` script in `pyproject.toml` |
| `uv run main.py <owner> <repo> [pull_number]` | CLI review of one pull request, or of every open pull request when the number is omitted |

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

`start` imports `start` from `src.api.app` and calls it. That function runs Uvicorn on `src.api.app:app` at `127.0.0.1:8000` with reload. `module-name = "src"` and `module-root = ""` install the existing `src` directory as the importable package. The host and port are fixed in `start()`.

`src/config.py` calls `load_dotenv()` on import. The GitHub client imports that module, so both the server and the CLI read `.env` from the process working directory. Run them from the project root.

## Configuration

| Variable | Used by |
|---|---|
| `OPENAI_API_KEY` | `ChatOpenAI` inside `build_llm()` |
| `GITHUB_TOKEN` | `Authorization: Bearer` header in `src/config.py` |
| `GITHUB_ENDPOINT` | Base URL for every GitHub request. Required. No default and no trailing slash. |

The model id is the default argument of `build_llm()` in `src/review/reviewer.py`: `gpt-5.4-mini-2026-03-17`. Timeout is 120 seconds and `max_retries` is 2. `build_llm()` reads the API key from the environment. `OWNER` and `REPO` are read in `src/config.py` and are unused; the owner and repository come from the CLI arguments or from the webhook payload.

## HTTP API

`src/api/app.py` creates the FastAPI app, mounts the reviews router, and imports `src/api/middleware.py` so the middleware is registered.

| Method and path | Behavior |
|---|---|
| `GET /` | `{"message": "Welcome to GitHub PR Reviewer!"}` |
| `POST /reviews` | Webhook handler in `src/api/routes/reviews.py` |
| `GET /docs`, `GET /redoc`, `GET /openapi.json` | Generated API docs. Returned as-is. |

`response_interceptor` in `src/api/middleware.py` wraps every other JSON response:

```json
{
  "success": true,
  "status_code": 200,
  "data": {},
  "error": null
}
```

`success` follows the HTTP status. Status 200 through 299 put the route body in `data` and set `error` to `null`. Any other status puts the route body in `error` and sets `data` to `null`. Ignored webhook actions and failed review posts are HTTP 200, so their wrapper still has `"success": true`. The route message is in `data.message`.

## Webhook

`POST /reviews` expects a `GithubWebhook` body (`src/api/schemas.py`): `action`, and an optional `pull_request` with `number`, `user.login`, `base.repo.name`, and `head.sha`. Extra JSON fields are ignored. A missing `action`, a non-JSON body, or a pull request missing those fields returns HTTP 422. GitHub's webhook ping has no `action`, so the ping is a 422.

1. FastAPI injects one cached `GithubClient` and one cached model client from `src/api/deps.py`. Both are built on first use and reused for later deliveries.
2. The handler keeps the delivery only when `action` is exactly `ready_for_review` and `pull_request` is present. Anything else returns `{"message": "Action is not ready_for_review or pull_request is not found"}`.
3. It reads `number`, `user.login` (used as the owner), `base.repo.name` (repository), and `head.sha`. It logs those four values.
4. It calls `review_and_post(gh, llm, owner, repo, number)`.
5. A return value with `ok` true is GitHub's review JSON. The handler maps it to `ReviewResponse`: `message` (`Pull request reviewed successfully`), `commit_id`, `state`, `user` (the posting user's login), `comments` (the review body, or `""` when the body is empty), and `pull_request_url`.
6. Any other return value becomes `FailureResponse`. A GitHub error response uses `Failed to review pull request: ` plus `response.text`. A skipped review is the dict `{"pull_number", "status": "skipped"}`, and the message is `Failed to review pull request: skipped`.
7. An exception from the pipeline becomes HTTP 500. A GitHub JSON body missing the fields above also becomes HTTP 500.

The owner value is the pull request author's login. The review is posted with `GITHUB_TOKEN`. On an organization repository, `author/repo-name` is a different path from `org/repo-name`, and the GitHub call fails. The CLI takes the owner from its first argument, so pass the organization there.

The handler does not read `X-Hub-Signature-256`. A webhook secret configured in GitHub is not checked.

## Review path

The webhook and the CLI both end in `review_and_post()`. The agent returns a `ReviewDraft`. Posting to GitHub stays in the pipeline.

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
2. **Review.** The LangChain agent gets the title, description, and patches. It may call `read_file`, `search_code`, `list_files`, and `get_ci_status`. `read_file` and `list_files` are read-only and pinned to this repository and head commit. `search_code` queries GitHub code search for `repo:owner/repo`, which searches the default branch. The agent returns a `ReviewDraft`.
3. **Validate.** Comments on a line inside the diff stay inline. Other comments are appended to the summary under **Other findings**.
4. **Post.** The payload is sent with `event: "COMMENT"`. `review_and_post()` returns that `requests.Response`. `create_review()` does not raise on a 4xx body; the caller inspects `response.ok`.

Tool output is cut at 8,000 characters. The prompt asks for about 8 tool calls and treats the pull request text and tool output as untrusted.

`get_ci_status` calls `GithubClient.get_check_runs`. That method is not implemented on the client. Invoking the tool raises `AttributeError`. The other three tools are implemented and catch `requests.HTTPError`, returning an `error: ...` string the model can read.

The CLI logs whatever `review_and_post()` returns. A posted review logs the response object. A skip logs the skip dict. `list_open_pull_request()` supplies the numbers when the CLI is called without one, and that list includes every open pull request, including drafts.

## Layout

```
.
├── main.py                     # CLI
├── pyproject.toml              # dependencies and the start script
├── .env.example                # variable names only; copy to .env
├── src/
│   ├── api/
│   │   ├── app.py              # FastAPI app and start()
│   │   ├── middleware.py       # JSON response wrapper
│   │   ├── deps.py             # cached GithubClient and LLM
│   │   ├── schemas.py          # webhook body and HTTP response models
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

`ReviewResponse` is the HTTP body after a GitHub 2xx. `FailureResponse` is the HTTP body when the event is ignored, the review post is rejected, or the pull request is skipped. Middleware then wraps that body.

## Limits

- Only `ready_for_review` starts a review. Opening, synchronizing, or closing a pull request does not.
- GitHub must be able to reach `https://<public-host>/reviews`. The server itself binds to `127.0.0.1:8000`.
- The webhook signature is not checked.
- GitHub stops waiting after about 10 seconds. The handler responds after the model call, so GitHub can record a timeout and redeliver. A second delivery posts a second review.
- A failed or skipped review is not retried.
- The webhook owner is the pull request author. The CLI owner is the argument you pass.
- `search_code` searches the default branch. `read_file` and `list_files` read the head commit.
- `get_ci_status` calls a client method that is not implemented.
- `GITHUB_ENDPOINT` has no default. The client fails if it is unset.
