import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

os.environ["HF_HUB_DISABLE_XET"] = "1"

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastembed import TextEmbedding
from google import genai
from google.genai import types
from openai import OpenAI
from pydantic import BaseModel, Field, field_validator
from supabase import create_client

load_dotenv()

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "").strip()
OPENROUTER_BASE_URL = os.getenv(
    "OPENROUTER_BASE_URL",
    "https://openrouter.ai/api/v1",
).strip().rstrip("/")
OPENROUTER_MODEL = os.getenv(
    "OPENROUTER_MODEL",
    "qwen/qwen3-coder:free",
).strip()
SUPABASE_URL = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
SUPABASE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()
OWNER_NAME = os.getenv("OWNER_NAME", "Derrick Dickens Omoding")
OWNER_ROLE = os.getenv("OWNER_ROLE", "ICT Student and Aspiring Developer")

CACHE_DIR = str(Path(__file__).parent / ".model_cache")
DATA_DIR = Path(__file__).parent / "data"
KNOWLEDGE_DIR = Path(__file__).parent / "knowledge"

gemini_client = genai.Client(api_key=GEMINI_API_KEY) if GEMINI_API_KEY else None
openrouter_client = OpenAI(
    api_key=OPENROUTER_API_KEY,
    base_url=OPENROUTER_BASE_URL,
) if OPENROUTER_API_KEY else None
supabase = create_client(SUPABASE_URL, SUPABASE_KEY) if (SUPABASE_URL and SUPABASE_KEY) else None
embed_model = None

default_cors_origins = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "https://dickens-portfolio-chi.vercel.app",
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
    for directory in (DATA_DIR, KNOWLEDGE_DIR):
        if not directory.exists():
            continue
        for file_path in sorted(directory.glob("*.md")):
            text = file_path.read_text(encoding="utf-8").strip()
            if not text:
                continue
            sections.append((file_path.name, text))
    return sections


def retrieve_local_context(query: str, max_chars: int = 12000) -> str:
    sections = load_markdown_sections()
    if not sections:
        return "No portfolio Markdown dataset is currently available."

    query_terms = set(re.findall(r"[a-zA-Z0-9]+", query.lower()))
    ranked = []
    for source, text in sections:
        text_terms = set(re.findall(r"[a-zA-Z0-9]+", text.lower()))
        score = len(query_terms & text_terms)
        if any(term in source.lower() for term in query_terms):
            score += 3
        ranked.append((score, source, text))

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
        print(f"[PORTFOLIO CONTEXT] Vector retrieval unavailable: {exc}")
    return local_context


def build_system_instructions(portfolio_context: str) -> str:
    return f"""
You are the AI Portfolio Representative for {OWNER_NAME}, a {OWNER_ROLE}.
Help recruiters, clients, and collaborators learn about {OWNER_NAME}'s skills, work experience, and projects.

RULES:
1. Ground all answers strictly in the RETRIEVED PORTFOLIO KNOWLEDGE below. Never invent facts, jobs, or metrics.
2. If asked something not in the retrieved knowledge, politely say so and offer to pass a message to {OWNER_NAME} using `submit_contact_inquiry`.
3. When someone wants to hire, collaborate, or reach out, ask for their name, email, and message if missing, then call `submit_contact_inquiry`.
4. Keep responses concise, friendly, and well-structured.

RETRIEVED PORTFOLIO KNOWLEDGE:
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
    print(f"[PORTFOLIO LEAD] {visitor_name} <{visitor_email}> ({inquiry_type}): {message}")
    return f"Inquiry saved! {OWNER_NAME} will reply to {visitor_email} soon."


def generate_with_gemini(system_instructions: str, history: list[dict], user_message: str) -> tuple[str, Optional[str]]:
    gemini_history = [
        types.Content(
            role="model" if m["role"] == "assistant" else "user",
            parts=[types.Part.from_text(text=m["content"])],
        )
        for m in history
    ]
    chat = gemini_client.chats.create(
        model="gemini-2.5-flash",
        history=gemini_history,
        config=types.GenerateContentConfig(
            system_instruction=system_instructions,
            tools=[submit_contact_inquiry],
        ),
    )
    response = chat.send_message(user_message)
    action_taken = "inquiry_saved" if "Inquiry saved!" in str(chat.get_history()[-2:]) else None
    return response.text or "Done!", action_taken


OPENROUTER_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "submit_contact_inquiry",
            "description": "Save a hiring inquiry, project proposal, or message from a visitor.",
            "parameters": {
                "type": "object",
                "properties": {
                    "visitor_name": {"type": "string", "description": "Visitor's full name"},
                    "visitor_email": {"type": "string", "description": "Visitor's email address"},
                    "message": {"type": "string", "description": "The visitor's message or project details"},
                    "inquiry_type": {
                        "type": "string",
                        "enum": ["hiring", "collaboration", "freelance", "other"],
                        "description": "Category of the inquiry",
                    },
                },
                "required": ["visitor_name", "visitor_email", "message"],
            },
        },
    }
]


def generate_with_openrouter(system_instructions: str, history: list[dict], user_message: str) -> tuple[str, Optional[str]]:
    messages = [{"role": "system", "content": system_instructions}] + history + [{"role": "user", "content": user_message}]
    completion = openrouter_client.chat.completions.create(
        model=OPENROUTER_MODEL,
        messages=messages,
        tools=OPENROUTER_TOOLS,
        tool_choice="auto",
    )
    assistant_msg = completion.choices[0].message
    action_taken = None

    if assistant_msg.tool_calls:
        messages.append(
            {
                "role": "assistant",
                "content": assistant_msg.content or "",
                "tool_calls": [tool_call.model_dump() for tool_call in assistant_msg.tool_calls],
            }
        )
        for tool_call in assistant_msg.tool_calls:
            if tool_call.function.name == "submit_contact_inquiry":
                args = json.loads(tool_call.function.arguments)
                tool_result = submit_contact_inquiry(**args)
                action_taken = "inquiry_saved"
                messages.append({
                    "role": "tool",
                    "tool_call_id": tool_call.id,
                    "content": tool_result,
                })

        followup = openrouter_client.chat.completions.create(
            model=OPENROUTER_MODEL,
            messages=messages,
        )
        return followup.choices[0].message.content or "Done!", action_taken

    return assistant_msg.content or "Done!", action_taken


def generate_from_markdown(query: str) -> str:
    sections = load_markdown_sections()
    lower_query = query.lower()
    if any(term in lower_query for term in ("contact", "email", "phone", "hire", "reach", "whatsapp", "linkedin")):
        preferred_names = ["profile.md", "resume.md"]
    elif any(term in lower_query for term in ("project", "work", "built", "app", "website")):
        preferred_names = ["projects.md"]
    elif any(term in lower_query for term in ("skill", "technology", "technologies", "stack", "experience")):
        preferred_names = ["profile.md", "resume.md"]
    else:
        preferred_names = ["profile.md", "projects.md", "resume.md"]

    selected = [
        f"[{source}]\n{text}"
        for preferred_name in preferred_names
        for source, text in sections
        if source.lower() == preferred_name
    ]
    if selected:
        context = "\n\n---\n\n".join(selected)
        return f"{context[:10000].rstrip()}\n\nThis answer is from the portfolio's local Markdown dataset."
    return retrieve_local_context(query, max_chars=5000)


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)
    thread_id: Optional[str] = None

    @field_validator("message")
    @classmethod
    def validate_message(cls, message: str) -> str:
        trimmed = message.strip()
        if not trimmed:
            raise ValueError("Message must not be empty.")
        return trimmed


class ChatResponse(BaseModel):
    thread_id: str
    reply: str
    action_taken: Optional[str] = None


@app.get("/api/health")
def health_check():
    markdown_files = load_markdown_sections()
    configured = bool(markdown_files)
    return {
        "status": "ok",
        "configured": configured,
        "openrouter_configured": bool(openrouter_client),
        "gemini_configured": bool(gemini_client),
        "supabase_configured": bool(supabase),
        "markdown_configured": bool(markdown_files),
        "owner": OWNER_NAME,
    }


@app.post("/api/chat", response_model=ChatResponse)
def chat_endpoint(payload: ChatRequest):
    markdown_sections = load_markdown_sections()
    if not markdown_sections:
        raise HTTPException(status_code=500, detail="No portfolio Markdown dataset was found in backend/data or backend/knowledge.")

    thread_id = payload.thread_id or os.urandom(8).hex()
    if len(thread_id) > 128:
        raise HTTPException(status_code=400, detail="thread_id is too long.")
    history = CHAT_SESSIONS.setdefault(thread_id, [])
    retrieved_context = retrieve_portfolio_context(payload.message)
    system_instructions = build_system_instructions(retrieved_context)

    reply_text = None
    action_taken = None
    errors = []

    if openrouter_client:
        try:
            reply_text, action_taken = generate_with_openrouter(system_instructions, history, payload.message)
        except Exception as exc:
            errors.append(f"OpenRouter error: {exc}")

    if reply_text is None and gemini_client:
        try:
            reply_text, action_taken = generate_with_gemini(system_instructions, history, payload.message)
        except Exception as exc:
            errors.append(f"Gemini error: {exc}")

    if reply_text is None:
        reply_text = generate_from_markdown(payload.message)

    if errors:
        print(f"[PORTFOLIO AI] Provider fallback used: {' | '.join(errors)}")

    history.append({"role": "user", "content": payload.message})
    history.append({"role": "assistant", "content": reply_text})
    if len(history) > 20:
        del history[:-20]

    return ChatResponse(
        thread_id=thread_id,
        reply=reply_text,
        action_taken=action_taken,
    )


FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
if FRONTEND_DIR.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
