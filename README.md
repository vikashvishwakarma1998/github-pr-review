# GitHub PR Review Agent

An AI reviewer for GitHub pull requests. A FastAPI server listens for a repository webhook. When a pull request is marked ready for review, the agent reads the diff, checks surrounding code with read-only tools, and posts a review on the pull request.

Internals are in the [technical guide](docs/architecture.md).

## Install

1. Install [uv](https://docs.astral.sh/uv/) if you do not have it. Python 3.14 or newer is required; uv downloads it when it is missing.

   ```bash
   curl -LsSf https://astral.sh/uv/install.sh | sh
   ```

2. Clone the repository and enter it.

   ```bash
   git clone <your-repo-url>
   cd "Github PR Review"
   ```

3. Install dependencies. This creates `.venv/` from `uv.lock`.

   ```bash
   uv sync
   ```

4. Create a `.env` file in the project root. `.env` is gitignored. Do not commit it.

   ```dotenv
   OPENAI_API_KEY=sk-...
   GITHUB_TOKEN=github_pat_...
   GITHUB_ENDPOINT=https://api.github.com
   ```

   | Variable | Required | Purpose |
   |---|---|---|
   | `OPENAI_API_KEY` | Yes | Used by the reviewer model. |
   | `GITHUB_TOKEN` | Yes | Reads the pull request and posts the review. |
   | `GITHUB_ENDPOINT` | Yes | `https://api.github.com`, or `https://<host>/api/v3` for GitHub Enterprise Server. No trailing slash. |

   Give the token access to the repository you want reviewed:

   | Permission | Access |
   |---|---|
   | Pull requests | Read and write |
   | Contents | Read |
   | Checks | Read |

   A classic token with the `repo` scope also works.

## Run the server

```bash
uv run start
```

`start` is the script in `pyproject.toml`. It calls `start()` in `src/api/app.py`, which runs the FastAPI app with reload at http://127.0.0.1:8000.

Check that it is up:

```bash
curl http://127.0.0.1:8000/
```

The response is `{"message":"Hello, World!"}`.

## Connect the GitHub webhook

GitHub cannot call `127.0.0.1`. Expose port 8000 with a tunnel, then point a repository webhook at the public URL.

1. Start the server with `uv run start`.
2. Start a tunnel to port 8000 and copy the public `https` URL.
3. In the repository, open **Settings → Webhooks → Add webhook**.
4. Set **Payload URL** to `https://<public-host>/reviews`. The path must be `/reviews`.
5. Set **Content type** to `application/json`.
6. Choose **Let me select individual events**, enable **Pull requests**, and save.

The route `POST /reviews` reads the webhook body. It reviews the pull request only when `action` is `ready_for_review`. Other deliveries, including the webhook ping, get `{"message":"Invalid request"}` and do not call the model.

To trigger a review, open a draft pull request and click **Ready for review**. The server logs the owner, repository, pull request number, and head SHA, then posts the review to GitHub.

| Response | Meaning |
|---|---|
| `{"message":"Pull request reviewed successfully"}` | GitHub accepted the review. |
| `{"message":"Failed to review pull request"}` | GitHub rejected the review post. |
| `{"message":"Invalid request"}` | The event was not `ready_for_review`, or the body had no pull request. |

Each delivery posts a new review. Sending the same event again posts another one.

## Review from the command line

The CLI reviews one pull request, or every open pull request when the number is omitted. It does not use the webhook.

```bash
uv run main.py <owner> <repo> [pull_number]
```

```bash
uv run main.py octocat hello-world 42
uv run main.py octocat hello-world
```

## Tests

```bash
uv run pytest
```

Tests mock GitHub and the model. They do not need a token or an API key.
