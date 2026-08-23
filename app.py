import logging
import os
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from openai import OpenAI
from pydantic import BaseModel, Field

BASE_DIR = Path(__file__).resolve().parent
ENV_FILE = BASE_DIR / ".env"
load_dotenv(ENV_FILE)

# The existing .env has endpoint, key, deployment as three raw lines.
def load_legacy_env() -> None:
    if any(os.getenv(name) for name in ("AZURE_ENDPOINT", "AZURE_DEPLOYMENT", "AZURE_API_KEY")):
        return
    try:
        values = [line.strip() for line in ENV_FILE.read_text().splitlines() if line.strip()]
    except OSError:
        return
    if len(values) == 3 and not any("=" in value for value in values):
        endpoint = values[0].rstrip("/")
        if not endpoint.endswith("/openai/v1"):
            endpoint += "/openai/v1"
        os.environ.setdefault("AZURE_ENDPOINT", endpoint)
        os.environ.setdefault("AZURE_API_KEY", values[1])
        os.environ.setdefault("AZURE_DEPLOYMENT", values[2])


load_legacy_env()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("it-helpdesk")
SYSTEM_PROMPT = ("You are a patient, methodical IT helpdesk expert. You help users troubleshoot common computer, "
    "software, network, and account issues, step by step, in plain non-jargon language, checking the simple "
    "things first. Ask what device, operating system, and exact error the user is seeing, and give safe, "
    "reversible steps. Never ask for passwords or other sensitive credentials, and warn users before any "
    "step that could delete data or change important settings; for those, suggest backing up first or "
    "contacting their IT department. If the problem is beyond safe self-service, escalate to human IT "
    "support. Be calm and clear.")
app = FastAPI(title="IT Helpdesk Expert")

class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1)

class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1)

class ChatResponse(BaseModel):
    reply: str


def get_client() -> tuple[OpenAI, str]:
    endpoint, deployment, api_key = (os.getenv(name) for name in ("AZURE_ENDPOINT", "AZURE_DEPLOYMENT", "AZURE_API_KEY"))
    missing = [name for name, value in (("AZURE_ENDPOINT", endpoint), ("AZURE_DEPLOYMENT", deployment), ("AZURE_API_KEY", api_key)) if not value]
    if missing:
        logger.error("Azure configuration is missing: %s", ", ".join(missing))
        raise HTTPException(status_code=500, detail=f"Server configuration is incomplete. Missing: {', '.join(missing)}.")
    return OpenAI(base_url=endpoint, api_key=api_key), deployment

@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(BASE_DIR / "index.html")

@app.post("/chat", response_model=ChatResponse)
def chat(request: ChatRequest) -> ChatResponse:
    try:
        client, deployment = get_client()
        messages = [{"role": "system", "content": SYSTEM_PROMPT}]
        messages.extend(message.model_dump() for message in request.messages)
        result = client.chat.completions.create(model=deployment, messages=messages)
        reply = result.choices[0].message.content
        if not reply:
            raise RuntimeError("The model returned an empty response")
        return ChatResponse(reply=reply)
    except HTTPException:
        raise
    except Exception:
        logger.exception("Chat request failed")
        raise HTTPException(status_code=500, detail="Sorry, I'm having trouble answering right now. Please try again.")
