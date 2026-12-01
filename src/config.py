from dotenv import load_dotenv

load_dotenv()
import os

TOKEN = os.getenv("GITHUB_TOKEN")
REPO = os.getenv("REPO")
OWNER = os.getenv("OWNER")

url = os.getenv("GITHUB_ENDPOINT")


headers = {
    "Authorization": f"Bearer {TOKEN}",
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
}
