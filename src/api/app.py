from fastapi import FastAPI

from src.api.routes import reviews

app = FastAPI()

app.include_router(reviews.router)


@app.get("/")
def read_root():
    return {"message": "Hello, World!"}


def start() -> None:
    import uvicorn

    uvicorn.run("src.api.app:app", host="127.0.0.1", port=8000, reload=True)
