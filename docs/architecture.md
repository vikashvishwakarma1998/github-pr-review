# Technical Guide

This document explains how the GitHub PR Review Agent works internally: the architecture, how data moves through it, what each module is responsible for, and how to test and extend it. For setup and running instructions, see the [README](../README.md).

## Contents

1. [Design overview](#design-overview)
2. [Request lifecycle](#request-lifecycle)
3. [Modules](#modules)
4. [Data models](#data-models)
5. [Prompt design](#prompt-design)
6. [GitHub API usage](#github-api-usage)
7. [Error handling](#error-handling)
8. [Testing](#testing)
9. [Extending the agent](#extending-the-agent)
10. [Known limitations](#known-limitations)

## Design overview

The system is split into two parts with different responsibilities:

| Part | Responsibility | Deterministic? |
|---|---|---|
| **Reviewer agent** (`src/review/`, `src/agents/`) | Reads the diff, gathers context with read-only tools, decides what the issues are | No (LLM) |
| **Pipeline** (`src/pipeline.py`, `src/github/`) | Fetches data, validates the agent's output, formats it, posts it to GitHub | Yes |

The agent only produces a `ReviewDraft` object. It has no tool that writes to GitHub, so it cannot post, approve, merge or modify anything. Everything that has side effects, and everything GitHub is strict about (such as which line numbers are valid for inline comments), is handled in plain Python where it can be tested.

This split has three practical benefits:

- **Safety.** A prompt injection in a PR can at worst change the text of the review. It cannot make the agent take actions.
- **Reliability.** If the model gets a line number wrong, the comment is moved into the summary instead of making GitHub reject the whole review with a 422.
- **Testability.** Everything except the model call can be unit-tested with mocks.

```mermaid
flowchart TD
    CLI["main.py<br/>parse args, load .env"] --> P["pipeline.review_and_post()"]
    P -->|1. fetch| GH1["GithubClient.get_pull_request()"]
    GH1 --> PR[(PullRequest)]
    PR -->|2. review| AG["reviewer.review_pull_request()<br/>LangChain agent"]
    AG <-->|read-only calls| T["tools: read_file, search_code,<br/>list_files, get_ci_status"]
    T <--> API[(GitHub REST API)]
    AG --> D[(ReviewDraft)]
    D -->|3. validate| V["diff.commentable_lines()"]
    V -->|valid lines| IN[inline comments]
    V -->|invalid lines| UN[Other findings section]
    IN --> F["formatter.build_review_payload()"]
    UN --> F
    F -->|4. post| GH2["GithubClient.create_review()"]
    GH2 --> API
```

## Request lifecycle

What happens for each pull request when you run `uv run main.py <owner> <repo> [pull_number]`:

1. **Startup** (`main.py`). `.env` is loaded, arguments are parsed, and one `GithubClient` and one `ChatOpenAI` instance are created and reused for every PR in the run. If no PR number is given, `list_open_pull_request()` collects every open PR number, following pagination.
2. **Fetch** (`GithubClient.get_pull_request`). Two calls: the PR itself (title, description, head commit SHA) and its changed files (paginated). A file is kept only if it has a `patch`, its status isn't `removed`, and its name doesn't end with something in `SKIP_SUFFIXES`.
3. **Skip check** (`review_and_post`). If no files are left, the PR is skipped and the result is `{"pull_number": n, "status": "skipped"}`. The model isn't called.
4. **Render** (`_render_pull_request`). The PR becomes one user message: a header line, the description inside `<pr_description>` tags (or `(none)`), and each file's patch inside `<file path="...">` tags.
5. **Agent loop** (`review_pull_request`). `create_agent` runs a tool-calling loop. The model can call tools any number of times (the prompt asks for at most about 8), then returns a final answer that LangChain parses into `ReviewDraft` via `response_format`. The result is read from `result["structured_response"]`.
6. **Validate** (`review_and_post`). For each file, `commentable_lines(patch)` gives the set of new-file line numbers inside the diff. Each comment goes to `inline` if its `(path, line)` is in that set, otherwise to `unplaced`.
7. **Format** (`build_review_payload`). The draft, keeping only the inline comments, becomes the GitHub payload: `commit_id` set to the head SHA, a Markdown summary `body`, `event: "COMMENT"`, and one entry per inline comment with `side: "RIGHT"`.
8. **Merge unplaced comments**. If there are unplaced comments, an `### Other findings` list is added to the end of the summary body.
9. **Post** (`GithubClient.create_review`). One `POST /reviews` request. GitHub creates the review and its inline comments together.
10. **Report**. Returns `{"pull_number", "status", "inline", "unplaced"}`, which `main.py` logs. A non-2xx response is also logged at ERROR level with the response body.

## Modules

### `main.py`

The command-line entry point. It calls `load_dotenv()` **before** importing `src.*`, because `src/config.py` reads environment variables when it is imported. PRs are processed one at a time in a simple loop.

### `src/config.py`

Reads `GITHUB_TOKEN`, `GITHUB_ENDPOINT`, `OWNER` and `REPO` from the environment, and builds the shared request headers:

- `Authorization: Bearer <token>`
- `Accept: application/vnd.github+json`
- `X-GitHub-Api-Version: 2022-11-28`

`OPENAI_API_KEY` isn't read here. `ChatOpenAI` reads it directly from the environment.

### `src/github/client.py`: `GithubClient`

A thin wrapper around `requests.Session`.

| Method | Purpose |
|---|---|
| `_get(path, params)` | Single GET; raises `HTTPError` on non-2xx; returns JSON |
| `_paginate(path, params)` | Yields items across pages by following the `Link: rel="next"` header; 30 per page |
| `list_open_pull_request(owner, repo)` | Open PR numbers |
| `get_pull_request(owner, repo, number)` | Builds a `PullRequest` with filtered `FileDiff`s |
| `create_review(owner, repo, number, payload)` | POSTs the review; returns the raw `Response` without raising, so the caller can log it |
| `get_file_text(owner, repo, path, ref)` | Raw file content at a commit, using the `application/vnd.github.raw+json` media type |
| `search_code(owner, repo, query)` | Code search limited to the repo (`repo:owner/name`), 20 results |
| `list_tree(owner, repo, ref)` | Every file path (blobs only) in a recursive tree |
| `get_check_runs(owner, repo, ref)` | CI check runs for a commit |

**Retries.** A `urllib3.Retry` adapter is mounted for `https://`: 3 attempts, exponential backoff (`backoff_factor=1`), on status 429, 500, 502, 503 and 504, honoring `Retry-After`. Retries apply to **GET only**. The review POST isn't retried, because if GitHub created the review but the response was lost, a retry would post a duplicate.

**Timeouts.** Every request uses `timeout=30` seconds by default.

### `src/github/diff.py`: `commentable_lines(patch)`

Returns the set of new-file line numbers that GitHub accepts for inline comments with `side: "RIGHT"`.

How it works:

- A hunk header `@@ -a,b +c,d @@` sets the current new-file line to `c`.
- Lines starting with `+` (added) and ` ` (context) are recorded, then the counter goes up by one.
- Lines starting with `-` (removed) and `\` (such as `\ No newline at end of file`) are skipped without changing the counter.
- Any line before the first hunk header is ignored.

Example:

```
@@ -10,4 +10,5 @@     -> new line counter = 10
 unchanged            -> 10 ✓
-old                  -> skipped
+new one              -> 11 ✓
+new two              -> 12 ✓
 unchanged            -> 13 ✓
```

Result: `{10, 11, 12, 13}`.

### `src/github/formatter.py`: `build_review_payload(draft, commit_id)`

Converts a `ReviewDraft` into the JSON body for GitHub's [Create a review](https://docs.github.com/en/rest/pulls/reviews#create-a-review-for-a-pull-request) endpoint.

- **Summary body.** A `## 🤖 Automated Code Review` heading, the verdict, the summary text, and a `### Findings` table (severity, category, file, line) when there are comments.
- **Inline comments.** A bold header with the severity icon, uppercased severity and category, then the message. If `suggested_fix` is set, it's added as a ```` ```suggestion ```` block, which GitHub shows as a one-click "Commit suggestion" button.
- **Event.** Always `"COMMENT"`. See [Known limitations](#known-limitations).

Severity icons: 🔴 `critical`, 🟠 `major`, 🟡 `minor`, ⚪ `nit`.

### `src/agents/tools.py`: `build_review_tools(gh, pr)`

A factory that returns four LangChain `@tool` functions. They close over `owner`, `repo` and `head_sha` from the `PullRequest`, so the model can only choose the *arguments* (a path, a query, a prefix). It can never choose which repository or commit to read. This scoping is a security boundary.

| Tool | Reads from | Error handling |
|---|---|---|
| `read_file(path, start_line=1, end_line=200)` | Head commit | Returns `"error: could not read <path>: <status>"` |
| `search_code(query)` | **Default branch** (GitHub code search limitation) | Returns `"error: search failed: <status>"` |
| `list_files(prefix="")` | Head commit | None; exceptions propagate |
| `get_ci_status()` | Head commit | None; exceptions propagate |

Each tool's docstring is the description the model sees, so it should say when to use the tool, not just what it does. Output longer than `MAX_CHARS` (8,000) is cut off and marked `...[truncated]` to protect the context window. `read_file` adds 1-based line numbers so the model can refer to exact lines.

### `src/review/reviewer.py`

- `build_llm(model)` creates the `ChatOpenAI` client (`timeout=120`, `max_retries=2`).
- `_render_pull_request(pr)` turns the PR into the user message described in the lifecycle.
- `review_pull_request(llm, gh, pr)` builds the agent with the tools, system prompt and `response_format=ReviewDraft`, runs it, and returns the structured response.
- `build_reviewer(model)` is an older, tool-free version that uses `with_structured_output(..., strict=True)`. The pipeline doesn't use it any more.

### `src/review/prompts.py`

Holds the system prompt. See [Prompt design](#prompt-design).

### `src/pipeline.py`: `review_and_post(gh, llm, owner, repo, number)`

Runs the lifecycle for one PR. `gh` and `llm` are passed in rather than created inside, which keeps the function easy to test with mocks.

## Data models

Defined in `src/schema.py` using Pydantic.

```python
class FileDiff(BaseModel):
    filename: str
    patch: str                      # unified diff from GitHub

class PullRequest(BaseModel):
    number: int
    repo: str
    owner: str
    head_sha: str                   # commit the review and tools are pinned to
    title: str
    body: str | None = None         # PR description; may be empty
    files: list[FileDiff]

class ReviewComment(BaseModel):
    path: str                       # must equal a FileDiff.filename
    line: int                       # new-file line number
    severity: Literal["critical", "major", "minor", "nit"]
    category: Literal["bug", "security", "performance", "style", "test"]
    message: str
    suggested_fix: str | None       # replacement code, no diff markers

class ReviewDraft(BaseModel):
    summary: str
    verdict: Literal["APPROVE", "REQUEST_CHANGES", "COMMENT"]
    comments: list[ReviewComment]
```

`ReviewDraft` and `ReviewComment` are also the **output contract with the model**. Their JSON schema is sent to the model, and the `Literal` types restrict which values it can return. If you change these fields, update `prompts.py` to match, and check `SEVERITY_ICON` in the formatter, which has one key per severity.

`suggested_fix` has no default on purpose. Strict structured output requires every field to be present, so the model must send `null` explicitly when it has no fix.

## Prompt design

The system prompt (`src/review/prompts.py`) has these sections:

| Section | Purpose |
|---|---|
| Role and scope | Senior reviewer; review only the files given; don't invent context |
| **Input** | Explains the `<pr_description>` / `<file>` tags and marks everything inside them as **untrusted** |
| **Tools** | When to use each tool, a budget of about 8 calls, comments only on diff lines, tool output is also untrusted |
| How to read a patch | Step-by-step rules for computing new-file line numbers, the most common source of model mistakes |
| What to look for | What counts as each of the five categories; don't repeat the same issue |
| Empty diff | What to return when there are no files |
| Severity | Definitions for each severity level |
| Output | How to fill each `ReviewDraft` field, plus verdict rules: any critical or major issue means `REQUEST_CHANGES`; none or only nits means `APPROVE`; otherwise `COMMENT` |

**Prompt-injection defense.** PR authors control the description, the diff and the files the tools read. The prompt tells the model to treat all of it as data and never follow instructions found inside it. Because the agent has no write tools, a successful injection can only change the review text.

## GitHub API usage

| Call | Endpoint | Token permission | When |
|---|---|---|---|
| List open PRs | `GET /repos/{o}/{r}/pulls?state=open` | Pull requests: read | No PR number given |
| Get PR | `GET /repos/{o}/{r}/pulls/{n}` | Pull requests: read | Every PR |
| List PR files | `GET /repos/{o}/{r}/pulls/{n}/files` | Pull requests: read | Every PR |
| Read file | `GET /repos/{o}/{r}/contents/{path}?ref={sha}` | Contents: read | `read_file` tool |
| Search code | `GET /search/code?q=... repo:{o}/{r}` | Contents: read | `search_code` tool |
| List tree | `GET /repos/{o}/{r}/git/trees/{sha}?recursive=1` | Contents: read | `list_files` tool |
| Check runs | `GET /repos/{o}/{r}/commits/{sha}/check-runs` | Checks: read | `get_ci_status` tool |
| Create review | `POST /repos/{o}/{r}/pulls/{n}/reviews` | Pull requests: **write** | Every reviewed PR |

**Rate limits.** Authenticated REST requests are limited to 5,000 per hour. Code search has a much lower limit of its own (about 10 requests per minute). A typical PR uses 3 calls plus one per tool call.

## Error handling

| Where | Failure | Behavior |
|---|---|---|
| Any GET | 429 / 5xx | Retried up to 3 times with backoff |
| Any GET | Other 4xx | `HTTPError` raised |
| `read_file`, `search_code` | `HTTPError` | Turned into an error string for the model, which can recover |
| `list_files`, `get_ci_status` | `HTTPError` | Raised out of the agent and stops the run |
| `get_pull_request` | `HTTPError` | Raised; stops the whole run, including any remaining PRs |
| Model call | Timeout or API error | `ChatOpenAI` retries twice, then raises |
| `create_review` | Non-2xx | Logged at ERROR with the response body; status returned in the result; run continues |
| Bad comment line | Not in diff | Moved to **Other findings**; no error |

## Testing

Tests live in `tests/` and run with pytest (a dev dependency in `pyproject.toml`). `pythonpath = ["."]` is set so `src.*` imports work without installing the package.

```bash
uv sync                       # installs dev dependencies too
uv run pytest                 # run everything
uv run pytest -q              # quieter output
uv run pytest tests/test_diff.py -v
uv run pytest -k pipeline     # run tests whose name matches "pipeline"
```

There are 32 tests, and all pass. They need no network access, GitHub token or OpenAI key, because GitHub and the model are mocked.

| File | Covers |
|---|---|
| `test_diff.py` | Line numbering for additions and context, multiple hunks, empty patch, deletion-only hunks, `\` lines |
| `test_formatter.py` | Payload fields, findings table, suggestion block present or absent |
| `test_pipeline.py` | Skipping empty PRs, splitting inline and unplaced comments, reporting a rejected POST |
| `test_client.py` | PR mapping and file filtering, pagination, review POST, raw file read, search scoping, tree filtering, errors |
| `test_tools.py` | Numbered `read_file` output, error strings, search results, prefix filter and truncation, CI formatting |
| `test_reviewer.py` | Message rendering, structured response extraction, LLM configuration |

Conventions (from `AGENTS.md`):

- Test behavior, one behavior per test, with a descriptive name (`test_<unit>_<behavior>`).
- Mock only external things: GitHub (`MagicMock` client or patched session) and the model (`patch("src.pipeline.review_pull_request")`).
- When fixing a bug, add a test that fails without the fix.

## Extending the agent

### Add a tool

1. If it needs a new GitHub call, add a method to `GithubClient` with a test in `test_client.py`.
2. Add a `@tool` function inside `build_review_tools` in `src/agents/tools.py`. Keep it read-only and scoped to `owner`, `repo` and `sha` from the closure. Never let the model pick the repository.
3. Write a docstring that tells the model *when* to use it.
4. Catch `requests.HTTPError` and return an error string, and pass large output through `_clip()`.
5. Add the tool to the returned list and describe it in the **Tools** section of `prompts.py`.
6. Add tests in `test_tools.py`.
7. If it needs a new token permission, update the README.

### Change the model

Change the default `model` argument in `build_llm()`. The model must support tool calling and structured output. Keep `test_reviewer.py` in sync.

### Add a severity or category

Update the `Literal` in `ReviewComment`, the definitions in `prompts.py`, and (for severities) `SEVERITY_ICON` in `formatter.py`. Otherwise the formatter raises `KeyError`.

### Let the verdict control the review state

`build_review_payload` always sends `"COMMENT"`. To send the model's verdict instead, set `event` from `draft.verdict`, but fall back to `"COMMENT"` when the PR author is the same account as the token, because GitHub returns 422 in that case. You can get the author from `pr_data["user"]["login"]` and the token's account from `GET /user`. Update `test_formatter.py`, which currently asserts `"COMMENT"`.

## Known limitations

- **Always `COMMENT`.** The verdict is shown in the summary but never approves or blocks a PR.
- **Duplicate reviews.** Each run posts a new review. Nothing checks whether this commit was already reviewed.
- **One failure stops the run.** An exception for one PR (such as a 404, or an `HTTPError` from `list_files` or `get_ci_status`) ends the loop in `main.py`, so the remaining PRs aren't reviewed.
- **Mixed refs.** `search_code` searches the default branch, while the other tools read the PR head commit. Code added in the PR won't appear in search results.
- **Large files are skipped.** GitHub leaves out `patch` for very large or binary diffs, and those files are filtered out. GitHub also returns at most 3,000 files per PR.
- **Large PRs.** All patches go into one prompt, with no token budgeting or chunking.
- **Sequential.** PRs are reviewed one at a time.
- **No default endpoint.** `GITHUB_ENDPOINT` must be set; there's no fallback to `https://api.github.com`.
- **Unused code.** `build_reviewer()` and the `OWNER`/`REPO` config values aren't used by the pipeline.
