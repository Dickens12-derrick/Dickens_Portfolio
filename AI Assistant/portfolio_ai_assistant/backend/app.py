import functools
import json
import logging
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from typing import Optional

os.environ["HF_HUB_DISABLE_XET"] = "1"

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastembed import TextEmbedding
from google import genai
from google.genai import types
# The OpenAI SDK is used only as an OpenAI-compatible client for OpenRouter.
# No OPENAI_API_KEY is read or used anywhere in this API.
from openai import OpenAI
from pydantic import BaseModel, Field, field_validator
from supabase import create_client

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)
logger = logging.getLogger("portfolio_assistant")

load_dotenv()


def _select_gemini_key(primary: Optional[str], secondary: Optional[str]) -> tuple[str, Optional[str]]:
    primary_key = (primary or "").strip()
    secondary_key = (secondary or "").strip()
    if primary_key:
        return primary_key, "GEMINI_API_KEY"
    if secondary_key:
        return secondary_key, "GEMINI_API_KEY_2"
    return "", None


def _configured_value(name: str, default: str) -> str:
    return (os.getenv(name) or "").strip() or default


GEMINI_API_KEY, GEMINI_KEY_SOURCE = _select_gemini_key(
    os.getenv("GEMINI_API_KEY"),
    os.getenv("GEMINI_API_KEY_2"),
)
GEMINI_MODEL = _configured_value("GEMINI_MODEL", "gemini-2.5-flash")
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "").strip()
OPENROUTER_BASE_URL = "https://openrouter.ai"
OPENROUTER_MODEL = "openrouter/free"
SUPABASE_URL = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
SUPABASE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()
OWNER_NAME = os.getenv("OWNER_NAME", "Derrick Dickens Omoding")
OWNER_ROLE = os.getenv("OWNER_ROLE", "ICT Student and Aspiring Developer")

CACHE_DIR = str(Path(__file__).parent / ".model_cache")
DATA_DIR = Path(__file__).parent / "data"

gemini_client = genai.Client(api_key=GEMINI_API_KEY) if GEMINI_API_KEY else None
# The SDK appends /chat/completions to this fixed OpenRouter API base URL.
openrouter_client = OpenAI(
    api_key=OPENROUTER_API_KEY,
    base_url=OPENROUTER_BASE_URL,
) if OPENROUTER_API_KEY else None
supabase = create_client(SUPABASE_URL, SUPABASE_KEY) if (SUPABASE_URL and SUPABASE_KEY) else None
embed_model = None
gemini_permission_denied = False
gemini_permission_lock = Lock()

startup_summary = (
    "[STARTUP] Provider order: OpenRouter -> Gemini -> local Markdown answers | "
    f"Gemini configured={bool(gemini_client)} (key={GEMINI_KEY_SOURCE}, model={GEMINI_MODEL}) | "
    f"OpenRouter configured={bool(openrouter_client)} (model={OPENROUTER_MODEL}) | "
    f"Supabase configured={bool(supabase)} | OpenAI disabled"
)
logger.info(startup_summary)
print(startup_summary, flush=True)

default_cors_origins = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "https://vercel.app",
]
configured_cors_origins = [
    origin.strip().rstrip("/")
    for origin in os.getenv("CORS_ORIGINS", "").split(",")
    if origin.strip()
]
cors_origins = list(dict.fromkeys([*default_cors_origins, *configured_cors_origins]))

app = FastAPI(title=f"{OWNER_NAME} Portfolio AI Assistant API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

INQUIRIES_LOG = Path(__file__).parent / "inquiries.jsonl"
CHAT_SESSIONS: dict[str, list[dict]] = {}


def load_markdown_sections() -> list[tuple[str, str]]:
    sections = []
    if not DATA_DIR.exists():
        return sections
    for file_path in sorted(DATA_DIR.glob("*.md")):
        text = file_path.read_text(encoding="utf-8").strip()
        if not text:
            continue
        sections.append((file_path.name, text))
    return sections


CONTEXT_STOPWORDS = {
    "a", "an", "and", "are", "about", "can", "could", "do", "does", "for", "from",
    "he", "her", "him", "his", "how", "i", "in", "is", "it", "me", "my", "of", "on",
    "or", "please", "she", "tell", "the", "their", "this", "to", "was", "were", "what",
    "when", "where", "which", "who", "with", "would", "you", "your",
}


def _split_markdown_sections(source: str, text: str) -> list[tuple[str, str]]:
    """Split a Markdown document into heading-keyed context chunks."""
    chunks = []
    title = source
    lines = []
    for line in text.splitlines():
        if line.lstrip().startswith("#"):
            if lines:
                body = "\n".join(lines).strip()
                if body:
                    chunks.append((title, body))
            title = f"{source} - {line.lstrip('# ').strip()}"
            lines = []
        else:
            lines.append(line)
    body = "\n".join(lines).strip()
    if body:
        chunks.append((title, body))
    return chunks


def retrieve_local_context(query: str, max_chars: int = 12000) -> str:
    """Select relevant Markdown sections to pass to the LLM as system context."""
    sections = load_markdown_sections()
    if not sections:
        return "No portfolio Markdown dataset is currently available."

    query_terms = set(re.findall(r"[a-zA-Z0-9]+", query.lower())) - CONTEXT_STOPWORDS
    chunks = [
        (label, body)
        for source, text in sections
        for label, body in _split_markdown_sections(source, text)
    ]

    ranked = []
    for label, body in chunks:
        label_terms = set(re.findall(r"[a-zA-Z0-9]+", label.lower())) - CONTEXT_STOPWORDS
        body_terms = set(re.findall(r"[a-zA-Z0-9]+", body.lower()))
        score = len(query_terms & body_terms) + 3 * len(query_terms & label_terms)
        if score:
            ranked.append((score, label, body))

    if not ranked:
        ranked = [(0, source, text) for source, text in sections]

    ranked.sort(key=lambda item: item[0], reverse=True)
    output = []
    remaining = max_chars
    for _, source, text in ranked:
        chunk = f"[{source}]\n{text}"
        if len(chunk) > remaining:
            chunk = chunk[:remaining].rsplit("\n", 1)[0]
        if chunk:
            output.append(chunk)
            remaining -= len(chunk)
        if remaining <= 0:
            break
    return "\n\n---\n\n".join(output)


def retrieve_portfolio_context(query: str, match_threshold: float = 0.45, match_count: int = 5) -> str:
    """Fetch vector matches when configured, always retaining local Markdown as fallback."""
    local_context = retrieve_local_context(query)
    if not supabase:
        return local_context

    try:
        global embed_model
        if embed_model is None:
            embed_model = TextEmbedding(
                model_name="BAAI/bge-small-en-v1.5",
                cache_dir=CACHE_DIR,
            )
        query_embedding = next(embed_model.embed([query])).tolist()
        res = supabase.rpc(
            "match_portfolio_documents",
            {
                "query_embedding": query_embedding,
                "match_threshold": match_threshold,
                "match_count": match_count,
            },
        ).execute()
        rows = res.data or []
        if rows:
            vector_context = "\n\n---\n\n".join(
                f"[{row['source']}]\n{row['content']}" for row in rows
            )
            return f"{vector_context}\n\n---\n\nLOCAL PORTFOLIO DATASET:\n{local_context}"
    except Exception as exc:
        logger.warning("[PORTFOLIO CONTEXT] Vector retrieval unavailable: %s", exc)
        print(f"[PORTFOLIO CONTEXT] Vector retrieval unavailable: {exc}", flush=True)
    return local_context


def build_system_instructions(portfolio_context: str) -> str:
    return f"""
You are the AI Portfolio Representative for {OWNER_NAME}, a {OWNER_ROLE}.
Help recruiters, clients, and collaborators learn about {OWNER_NAME}'s skills, work experience, and projects.

RULES:
1. Ground factual claims about {OWNER_NAME} strictly in the PORTFOLIO KNOWLEDGE below. Never invent facts, jobs, or metrics.
2. Answer ONLY the visitor's specific question in natural, concise prose or short bullet points. For example, when asked how to contact {OWNER_NAME}, directly give his email, phone, and LinkedIn from the knowledge—do not paste whole documents.
3. NEVER dump raw Markdown file contents, `#` or `##` heading markers, filenames, source labels like [profile.md], or internal retrieval details into the reply. Use plain sentences or simple bullets instead of Markdown headings.
4. The current local Markdown dataset is authoritative if it conflicts with older vector-search results. If a detail is not documented, say the portfolio does not specify it instead of guessing. General ICT questions may be answered from the ICT advice in the knowledge.
5. When someone wants to hire, collaborate, or reach out, ask for their name, email, and message if missing, then call `submit_contact_inquiry`.
6. Respond naturally to greetings, thanks, and casual conversation. These do not need to be supported by the portfolio. Then invite the visitor to ask about {OWNER_NAME} or general ICT topics.

PORTFOLIO KNOWLEDGE (context only — never return this verbatim):
{portfolio_context}
"""


def submit_contact_inquiry(
    visitor_name: str,
    visitor_email: str,
    message: str,
    inquiry_type: str = "other",
) -> str:
    """Save a hiring inquiry, project proposal, or message from a visitor."""
    record = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "visitor_name": visitor_name,
        "visitor_email": visitor_email,
        "inquiry_type": inquiry_type,
        "message": message,
    }
    with open(INQUIRIES_LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(record) + "\n")
    print(f"[PORTFOLIO LEAD] {visitor_name} <{visitor_email}> ({inquiry_type}): {message}", flush=True)
