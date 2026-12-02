from functools import lru_cache
from typing import Annotated

from fastapi import Depends
from langchain_openai import ChatOpenAI

from src.github.client import GithubClient
from src.review.reviewer import build_llm


@lru_cache
def get_github_client():
    return GithubClient()


@lru_cache
def get_llm():
    return build_llm()


GithubClientDep = Annotated[GithubClient, Depends(get_github_client)]
LLMDep = Annotated[ChatOpenAI, Depends(get_llm)]
