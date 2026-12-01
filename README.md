# GitHub PR Review Agent

An AI code reviewer for GitHub pull requests. It reads a PR's diff, uses read-only tools to gather extra context from the repository, and posts a structured review back to GitHub: a summary with a findings table, plus inline comments on the exact changed lines (with GitHub `suggestion` blocks when a concrete fix is possible).

For internals (module details, data models, prompt design, error handling, extending), see the [Technical Guide](docs/architecture.md).

## How it works

The work is split into two parts: an **agent** that decides what to say, and a **deterministic pipeline** that decides where and how it is posted.

```
main.py (CLI)
  └── review_and_post()                    src/pipeline.py
        1. Fetch PR + changed files         src/github/client.py
        2. Agent reviews the diff           src/review/reviewer.py
             └── read-only tools            src/agents/tools.py
        3. Validate comment line numbers    src/github/diff.py
        4. Build review payload             src/github/formatter.py
        5. POST review to GitHub            src/github/client.py
```

1. **Fetch.** The PR metadata and changed files are loaded from the GitHub REST API. Removed files, files without a patch (binary or too large), and generated files (`.lock`, `package-lock.json`, `.min.js`, `.min.css`, `.svg`) are skipped. PRs with nothing left to review are skipped entirely.
2. **Review.** A LangChain agent (`create_agent` with `ChatOpenAI`) receives the PR title, description and diffs. It may call tools to look at surrounding code, then returns a structured `ReviewDraft` (summary, verdict, comments).
3. **Validate.** Each comment's line number is checked against the diff. GitHub only accepts inline comments on lines inside a hunk, so comments on any other line are not dropped; they are moved into an **Other findings** section of the summary instead.
4. **Format.** The draft is rendered into a GitHub review payload with severity icons (🔴 critical, 🟠 major, 🟡 minor, ⚪ nit).
5. **Post.** The review is submitted against the PR's head commit. Failures are logged with GitHub's status code and response body.

### Agent tools

All tools are read-only and scoped to the PR being reviewed, so the agent cannot touch other repositories or write anything.

| Tool | What it does | GitHub endpoint |
|---|---|---|
| `read_file(path, start_line, end_line)` | Reads numbered lines of a file at the PR head commit | `GET /repos/{owner}/{repo}/contents/{path}` |
| `search_code(query)` | Finds files matching a symbol or text (default branch only) | `GET /search/code` |
| `list_files(prefix)` | Lists file paths at the PR head commit, e.g. to check for tests | `GET /repos/{owner}/{repo}/git/trees/{sha}` |
| `get_ci_status()` | Lists CI check runs and their results for the head commit | `GET /repos/{owner}/{repo}/commits/{sha}/check-runs` |

Tool output is truncated at 8,000 characters. The system prompt asks the agent to use at most about 8 tool calls and to treat PR content and tool output as untrusted (prompt-injection protection).

## Project structure

```
.
├── main.py                  # CLI entry point
├── pyproject.toml           # Project metadata and dependencies
├── uv.lock                  # Locked dependency versions
├── .env                     # Local secrets (not committed)
├── docs/
│   └── architecture.md      # Technical guide
├── tests/                   # pytest suite (GitHub and the model are mocked)
└── src/
    ├── config.py            # Reads env vars, builds GitHub auth headers
    ├── schema.py            # Pydantic models: FileDiff, PullRequest, ReviewComment, ReviewDraft
    ├── pipeline.py          # review_and_post(): fetch → review → validate → post
    ├── agents/
    │   └── tools.py         # PR-scoped read-only LangChain tools
    ├── github/
    │   ├── client.py        # GitHub REST client (retries, pagination)
    │   ├── diff.py          # Computes which new-file lines are commentable
    │   └── formatter.py     # Builds the review payload (summary + inline comments)
    └── review/
        ├── prompts.py       # System prompt for the reviewer agent
        └── reviewer.py      # build_llm() and review_pull_request()
```

## Prerequisites

- **Python 3.14 or newer** (required by `pyproject.toml`)
- **[uv](https://docs.astral.sh/uv/)** for dependency and environment management
- **An OpenAI API key** with access to the model configured in `src/review/reviewer.py`
- **A GitHub token** with access to the target repository (see below)

Install uv if you don't have it:

```bash
# macOS / Linux
curl -LsSf https://astral.sh/uv/install.sh | sh

# or with Homebrew
brew install uv
```

## Setup

1. **Clone the repository and enter it.**

   ```bash
   git clone <your-repo-url>
   cd "Github PR Review"
   ```

2. **Install dependencies.** uv creates `.venv/` and installs the locked versions from `uv.lock`. If Python 3.14 isn't installed, uv will download it.

   ```bash
   uv sync
   ```

3. **Create a `.env` file** in the project root:

   ```dotenv
   OPENAI_API_KEY=sk-...
   GITHUB_TOKEN=github_pat_...
   GITHUB_ENDPOINT=https://api.github.com
   ```

   `.env` is already listed in `.gitignore`. Never commit it.

### Environment variables

| Variable | Required | Description |
|---|---|---|
| `OPENAI_API_KEY` | Yes | Read automatically by `ChatOpenAI`. |
| `GITHUB_TOKEN` | Yes | Sent as `Authorization: Bearer <token>` on every GitHub request. |
| `GITHUB_ENDPOINT` | Yes | GitHub API base URL with no trailing slash. Use `https://api.github.com` for github.com, or `https://<host>/api/v3` for GitHub Enterprise Server. There is no default, so the client fails if this is missing. |
| `OWNER`, `REPO` | No | Read by `src/config.py` but not used by the CLI; pass owner and repo as arguments instead. |

### GitHub token permissions

A [fine-grained personal access token](https://github.com/settings/personal-access-tokens) is recommended. Give it access to the repositories you want reviewed, with these repository permissions:

| Permission | Access | Needed for |
|---|---|---|
| Pull requests | **Read and write** | Reading PRs and their files, posting reviews |
| Contents | Read | `read_file`, `list_files`, `search_code` |
| Checks | Read | `get_ci_status` |
| Metadata | Read | Granted automatically |

A classic token with the `repo` scope also works. If the repository belongs to an organization, the organization may need to approve fine-grained tokens before they work.

Reference: [Endpoints available for fine-grained personal access tokens](https://docs.github.com/en/rest/authentication/endpoints-available-for-fine-grained-personal-access-tokens).

## Usage

```bash
uv run main.py <owner> <repo> [pull_number]
```

| Argument | Description |
|---|---|
| `owner` | User or organization that owns the repository |
| `repo` | Repository name |
| `pull_number` | Optional. Review only this PR. If omitted, **every open PR** in the repository is reviewed. |

Examples:

```bash
# Review a single PR
uv run main.py octocat hello-world 42

# Review all open PRs
uv run main.py octocat hello-world

# Show help
uv run main.py --help
```

Each PR logs a result line like:

```
INFO root result: {'pull_number': 42, 'status': 200, 'inline': 3, 'unplaced': 1}
```

- `status`: HTTP status from GitHub (`200` means the review was posted), or `"skipped"` if there were no reviewable files.
- `inline`: comments posted on specific diff lines.
- `unplaced`: comments whose line wasn't in the diff, moved to the **Other findings** section of the summary.

> **Note:** each run posts a new review. Running it twice on the same PR posts two reviews.

## Testing

```bash
uv run pytest
```

`uv sync` installs pytest as a dev dependency. The tests mock GitHub and the model, so they need no network, token or API key. See [Testing](docs/architecture.md#testing) in the technical guide for what each file covers.

## Configuration

- **Model:** change the default `model` argument of `build_llm()` in `src/review/reviewer.py`. Timeout is 120 seconds with 2 retries.
- **Skipped files:** edit `SKIP_SUFFIXES` in `src/github/client.py`.
- **Review rules:** severity definitions, categories, verdict rules and tool guidance are in `src/review/prompts.py`.
- **Tool output limit:** `MAX_CHARS` in `src/agents/tools.py`.
- **HTTP retries:** GET requests retry up to 3 times with backoff on 429 and 5xx responses, honoring `Retry-After`. The review POST is not retried, to avoid posting duplicates.

## Review verdict

The agent produces a verdict (`APPROVE`, `REQUEST_CHANGES` or `COMMENT`), which is shown in the review summary. The review itself is always submitted with `event: "COMMENT"` (see `src/github/formatter.py`), so it never approves or blocks a PR. This is intentional: GitHub returns **422** if a token tries to approve or request changes on a PR opened by the same account.

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `401 Unauthorized` | Token missing, expired or mistyped | Check `GITHUB_TOKEN` in `.env` |
| `403 Forbidden` when posting the review | Token lacks **Pull requests: write**, or the org hasn't approved the token | Update token permissions or request org approval |
| `404 Not Found` | Wrong owner/repo, or the token has no access to that repository | Check the arguments and the token's repository access |
| `422 Unprocessable Entity` | A comment line is outside the diff, or the event conflicts with PR authorship | Check the logged response body; inline lines are validated, so this usually points to the review event |
| `MissingSchema` / `Invalid URL 'None/...'` | `GITHUB_ENDPOINT` is not set | Add `GITHUB_ENDPOINT=https://api.github.com` to `.env` |
| `openai.AuthenticationError` | `OPENAI_API_KEY` missing or invalid | Check `.env` |
| `search_code` returns errors or nothing | Code search only indexes the default branch, and has its own lower rate limit | Expected; the agent can fall back to `read_file` |
| Result shows `'status': 'skipped'` | Every changed file was removed, binary, or in `SKIP_SUFFIXES` | Expected |

## Security notes

- Keep `.env` out of version control and rotate the token if it leaks.
- Give the token access only to the repositories it needs to review.
- PR descriptions, diffs and tool output are written by PR authors and are treated as untrusted. The prompt instructs the model to ignore any instructions inside them, but don't give the token more permissions than listed above.
