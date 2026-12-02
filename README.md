# GitHub PR Review Agent

An AI reviewer for GitHub pull requests. It reads the diff, looks at surrounding code with read-only tools, and posts a comment review on the pull request.

Two ways to run it:

- **Command line.** Review one pull request, or every open pull request in a repository.
- **Webhook.** A FastAPI server reviews a pull request when GitHub sends the `ready_for_review` or `edited` event.

Internals are in the [technical guide](docs/architecture.md).

## What you need

- A terminal on macOS, Linux, or Windows.
- [uv](https://docs.astral.sh/uv/). It installs Python 3.14 if that version is missing. This project requires Python 3.14 or newer.
- An OpenAI API key that can call `gpt-5.4-mini-2026-03-17`. That model id is the default in `build_llm()` in `src/review/reviewer.py`.
- A GitHub personal access token that can read the repository and write pull request reviews.
- The repository owner, repository name, and pull request number you want reviewed.

Commands below are run from the project root. That is the directory that contains `pyproject.toml`. The app loads `.env` from the current working directory.

## Install

1. Install uv if `uv` is not on your `PATH`.

   macOS or Linux:

   ```bash
   curl -LsSf https://astral.sh/uv/install.sh | sh
   ```

   Windows (PowerShell):

   ```powershell
   powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
   ```

   Open a new terminal afterward so `uv` is found. Installer details: [uv installation](https://docs.astral.sh/uv/getting-started/installation/).

2. Clone the repository and enter it. Skip this step if you already have the project open.

   ```bash
   git clone https://github.com/vikashvishwakarma1998/github-pr-review.git
   cd github-pr-review
   ```

3. Install dependencies and the Python version in `pyproject.toml`. This creates `.venv/` from `uv.lock`.

   ```bash
   uv sync
   ```

4. Confirm the interpreter:

   ```bash
   uv run python --version
   ```

   The version line starts with `Python 3.14`.

## Configure

Create a `.env` file in the project root. `.env` is gitignored. Keep it out of git.

```bash
cp .env.example .env
```

Edit `.env`. Use this shape, with your own values and no spaces around `=`:

```dotenv
OPENAI_API_KEY=sk-...
GITHUB_TOKEN=github_pat_...
GITHUB_ENDPOINT=https://api.github.com
```

| Variable | Required | Purpose |
|---|---|---|
| `OPENAI_API_KEY` | Yes | Sent to OpenAI by the reviewer model. |
| `GITHUB_TOKEN` | Yes | Reads the pull request and posts the review. Sent as `Authorization: Bearer <token>`. |
| `GITHUB_ENDPOINT` | Yes | `https://api.github.com` for GitHub.com. For GitHub Enterprise Server, use `https://<host>/api/v3`. No trailing slash. The client has no default; an empty value makes GitHub calls fail. |

There is no environment variable for the model. To use a different model, change the default `model` argument of `build_llm()` in `src/review/reviewer.py`, then restart the server or rerun the command.

### GitHub token

Create a fine-grained token at [Personal access tokens](https://github.com/settings/personal-access-tokens/new):

- Resource owner: the account that owns the repository.
- Repository access: the repository you want reviewed.
- Permissions:

  | Permission | Access |
  |---|---|
  | Pull requests | Read and write |
  | Contents | Read |
  | Checks | Read |

A classic token with the `repo` scope also works: [New classic token](https://github.com/settings/tokens/new). Classic `repo` access is what GitHub code search accepts for private repositories. The `search_code` tool calls that API. A fine-grained token can still post reviews; if code search rejects the token, that one tool returns an error string and the review continues.

## Run the server

```bash
uv run start
```

`start` is the script in `pyproject.toml`. It calls `start()` in `src/api/app.py`, which serves the app with auto-reload at http://127.0.0.1:8000. The host and port are fixed in that function. Leave this terminal running. Use a second terminal, still in the project root, for the commands below. Stop the server with Ctrl+C.

Check that it is up:

```bash
curl -s http://127.0.0.1:8000/
```

The JSON routes wrap every response. A healthy server returns:

```json
{
  "success": true,
  "status_code": 200,
  "data": {
    "message": "Welcome to GitHub PR Reviewer!"
  },
  "error": null
}
```

Interactive docs (HTML, unwrapped):

- http://127.0.0.1:8000/docs
- http://127.0.0.1:8000/redoc

The schemas on those pages are the inner payloads. A real `curl` to a JSON route returns the wrapper above, with that payload in `data` on success and in `error` on HTTP 4xx or 5xx.

### Try the webhook locally

This request is ignored. It does not call OpenAI or GitHub.

```bash
curl -s -X POST http://127.0.0.1:8000/reviews \
  -H "Content-Type: application/json" \
  -d '{"action":"opened","pull_request":{"number":1,"user":{"login":"octocat"},"base":{"repo":{"name":"Hello-World"}},"head":{"sha":"abc123"}}}'
```

Expected body:

```json
{
  "success": true,
  "status_code": 200,
  "data": {
    "message": "Action is not ready_for_review or pull_request is not found"
  },
  "error": null
}
```

`success: true` here means the HTTP status was 200. Read `data.message` to see whether a review was posted.

## Review from the command line

The CLI reviews one pull request, or every open pull request when the number is omitted. It uses the owner and repository you pass. It does not use the webhook. The review is posted on the pull request as a comment. The terminal prints a log line with the GitHub response object.

A review calls the model and can take a few minutes. `build_llm()` waits up to 120 seconds per model request and retries twice.

```bash
uv run main.py <owner> <repo> <pull_number>
```

Examples:

```bash
uv run main.py octocat hello-world 42
uv run main.py octocat hello-world
```

`<owner>` is the user or organization that owns the repository. `<repo>` is the repository name. `<pull_number>` is the pull request number from its URL.

Omitting `<pull_number>` reviews every open pull request, including drafts. If none are open, the command exits without posting.

A pull request whose remaining diff is empty is skipped. The log line is `{"pull_number": <n>, "status": "skipped"}`, and the model is not called. These files are dropped before review: removed files, files with no patch, and names ending in `.lock`, `package-lock.json`, `.min.js`, `.min.css`, or `.svg`.

A wrong owner, repository, or number raises a GitHub HTTP error and the process exits with a traceback.

## Connect the GitHub webhook

GitHub cannot call `127.0.0.1`. Expose port 8000 with an HTTPS tunnel, then point a repository webhook at the public URL.

1. Start the server with `uv run start`.
2. In another terminal, start a tunnel to port 8000 and copy the public `https` URL. With [ngrok](https://ngrok.com/):

   ```bash
   ngrok http 8000
   ```

   Any other tunnel that forwards HTTPS to `http://127.0.0.1:8000` works the same way.
3. In the repository, open **Settings → Webhooks → Add webhook**.
4. Set **Payload URL** to `https://<public-host>/reviews`. The path is `/reviews`.
5. Leave **Secret** empty. This server does not check `X-Hub-Signature-256`. Anyone who can POST to that public URL can start a review, which spends OpenAI credit and posts as your GitHub token. Share the tunnel URL only with people who should be able to do that.
6. Set **Content type** to `application/json`.
7. Choose **Let me select individual events**, enable **Pull requests**, and save.

GitHub's first delivery is a ping. A ping has no `action` field, so the server answers HTTP 422 and the wrapper has `"success": false`. That ping is expected. Later pull request deliveries include `action`.

The server reviews the pull request only when `action` is exactly `ready_for_review` and `pull_request` is present. Other pull request actions (`opened`, `synchronize`, `closed`, and so on) return the ignored message from the local `curl` above and do not call the model. `Ready_for_review` does not match; the value is case sensitive.

The webhook addresses the repository as `{pull_request.user.login}/{pull_request.base.repo.name}`. `user.login` is the pull request author. On a personal repository, when the author is the owner, that path is the repository and the review posts. On an organization repository the author login and the organization name differ, so GitHub is called at `author/repo-name` and the review fails. Review organization repositories with the CLI, and pass the organization as `<owner>`.

To trigger a webhook review, open a draft pull request on a personal repository you own and click **Ready for review**. The server log includes `owner`, `pr_number`, `repo`, and `head_sha`. The review then shows up on the pull request.

GitHub waits about 10 seconds for a webhook response. This server finishes the model call before it responds, and that call is usually longer than 10 seconds. GitHub can mark the delivery failed and send it again while the first call is still running. Each delivery that reaches `ready_for_review` posts a new review. For one review of a known pull request, use the CLI.

### Webhook responses

HTTP 200 responses still use `"success": true` in the wrapper. The inner `data.message` says what happened.

| `data.message` | Meaning |
|---|---|
| `Pull request reviewed successfully` | GitHub accepted the review. `data` also includes `commit_id`, `state`, `user`, `comments`, and `pull_request_url`. |
| `Failed to review pull request: <text>` | GitHub rejected the review. `<text>` is GitHub's response body. |
| `Failed to review pull request: skipped` | The pull request had no reviewable files. The model was not called. |
| `Action is not ready_for_review or pull_request is not found` | The event was ignored. |

A body that is not JSON, or a pull request object missing `number`, `user.login`, `base.repo.name`, or `head.sha`, returns HTTP 422. A GitHub or model exception returns HTTP 500. In both cases the wrapper looks like this, with FastAPI's error body in `error`:

```json
{
  "success": false,
  "status_code": 422,
  "data": null,
  "error": {}
}
```

## What gets posted

The GitHub review event is `COMMENT`. The model's verdict (`APPROVE`, `REQUEST_CHANGES`, or `COMMENT`) is written into the comment body. The review does not submit an approving or requesting-changes review state. Comments on a line inside the diff are inline. Comments on any other line are appended to the summary under **Other findings**.

## Tests

```bash
uv run pytest
```

Tests mock GitHub and the model. They do not need a token or an API key.

## Troubleshooting

| What you see | What to do |
|---|---|
| `uv: command not found` | Open a new terminal after installing uv, or add uv's bin directory to `PATH`. |
| `Python 3.14` was not selected | Run `uv sync` from the project root and check `uv run python --version`. |
| OpenAI `401` or model-not-found | Put a valid key in `OPENAI_API_KEY`. The key must be allowed to call `gpt-5.4-mini-2026-03-17`, or change that id in `src/review/reviewer.py`. |
| GitHub `401` | Replace `GITHUB_TOKEN`. The value is the token itself, with no `Bearer ` prefix in `.env`. |
| GitHub `404` on a webhook review | The webhook uses the pull request author's login as the owner. Use the CLI with the real owner and repository. |
| GitHub `403` or `422` when posting | Give the token pull request write access to that repository. |
| Webhook ping shows a failed delivery | Expected. The ping has no `action` and receives HTTP 422. Mark a draft **Ready for review** to send `ready_for_review`. |
| Webhook delivery times out in GitHub | Expected when the model takes longer than GitHub's wait. Check the pull request for the comment, and check the server log. |
| `Address already in use` | Something else is bound to port 8000. Stop that process, then run `uv run start` again. |
| `.env` changes seem ignored | Save the file in the project root and restart `uv run start` or the CLI from that same directory. |
