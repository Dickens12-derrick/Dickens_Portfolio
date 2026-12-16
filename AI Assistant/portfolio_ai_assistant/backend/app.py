import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastembed import TextEmbedding
from google import genai
from google.genai import types
from pydantic import BaseModel, Field
from supabase import create_client

load_dotenv()

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
SUPABASE_URL = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
SUPABASE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()
OWNER_NAME = os.getenv("OWNER_NAME", "Derrick Dickens Omoding")
OWNER_ROLE = os.getenv("OWNER_ROLE", "ICT Student and Aspiring Developer")

client = genai.Client(api_key=GEMINI_API_KEY) if GEMINI_API_KEY else None
supabase = create_client(SUPABASE_URL, SUPABASE_KEY) if (SUPABASE_URL and SUPABASE_KEY) else None
embed_model = TextEmbedding(model_name="BAAI/bge-small-en-v1.5")

app = FastAPI(title=f"{OWNER_NAME} Portfolio AI Assistant API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

INQUIRIES_LOG = Path(__file__).parent / "inquiries.jsonl"
CHAT_SESSIONS: dict[str, list] = {}


def retrieve_portfolio_context(query: str, match_threshold: float = 0.45, match_count: int = 5) -> str:
    """Embed the visitor's question and fetch top matching portfolio chunks from Supabase."""
    if not supabase:
        return ""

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
    if not rows:
        return "No matching portfolio records found for this query."

    return "\n\n---\n\n".join(
        f"[{row['source']}]\n{row['content']}" for row in rows
    )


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


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)
    thread_id: Optional[str] = None


class ChatResponse(BaseModel):
    thread_id: str
    reply: str
    action_taken: Optional[str] = None


@app.get("/api/health")
def health_check():
    return {
        "status": "ok",
        "gemini_configured": bool(GEMINI_API_KEY),
        "supabase_configured": bool(supabase),
        "owner": OWNER_NAME,
    }


@app.post("/api/chat", response_model=ChatResponse)
def chat_endpoint(payload: ChatRequest):
    if not client:
        raise HTTPException(status_code=500, detail="Missing GEMINI_API_KEY in backend/.env.")
    if not supabase:
        raise HTTPException(status_code=500, detail="Missing SUPABASE_URL or SUPABASE_SERVICE_ROLE_KEY in backend/.env.")

    try:
        thread_id = payload.thread_id or os.urandom(8).hex()
        history = CHAT_SESSIONS.setdefault(thread_id, [])

        retrieved_context = retrieve_portfolio_context(payload.message)
        system_instructions = build_system_instructions(retrieved_context)

        chat = client.chats.create(
            model="gemini-2.5-flash",
            history=history,
            config=types.GenerateContentConfig(
                system_instruction=system_instructions,
                tools=[submit_contact_inquiry],
            ),
        )

        response = chat.send_message(payload.message)
        CHAT_SESSIONS[thread_id] = chat.get_history()

        action_taken = "inquiry_saved" if "Inquiry saved!" in str(chat.get_history()[-2:]) else None

        return ChatResponse(
            thread_id=thread_id,
            reply=response.text or "Done!",
            action_taken=action_taken,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
if FRONTEND_DIR.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
