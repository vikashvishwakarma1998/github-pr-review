from fastapi import FastAPI

from src.api.routes import reviews

app = FastAPI(
    title="GitHub PR Reviewer",
    description="A GitHub PR Reviewer",
    version="0.1.0",
    contact={
        "name": "GitHub PR Reviewer",
        "url": "https://github.com/github/github-pr-reviewer",
    },
    docs_url="/docs",
    redoc_url="/redoc",
)

app.include_router(reviews.router)

import src.api.middleware  # noqa: F401


@app.get("/")
def read_root():
    return {"message": "Welcome to GitHub PR Reviewer!"}


def start() -> None:
    import uvicorn

    uvicorn.run("src.api.app:app", host="127.0.0.1", port=8000, reload=True)
