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
from google import genai
from google.genai import types
# The OpenAI SDK is used only as an OpenAI-compatible client for OpenRouter.
# No OPENAI_API_KEY is read or used anywhere in this API.
from openai import OpenAI
from pydantic import BaseModel, Field, field_validator

from ingest import (
    EMBEDDING_DIMENSIONS,
    MODEL_NAME as EMBEDDING_MODEL_NAME,
    TABLE_NAME as DOCUMENTS_TABLE,
    chunk_markdown_by_heading,
    get_source_category,
    normalize_source_name,
)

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
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
OPENROUTER_MODEL = _configured_value("OPENROUTER_MODEL", "meta-llama/llama-3.3-70b-instruct:free")
SUPABASE_URL = os.getenv("SUPABASE_URL", "").strip()
SUPABASE_SERVICE_ROLE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()
OWNER_NAME = os.getenv("OWNER_NAME", "Derrick Dickens Omoding")
OWNER_ROLE = os.getenv("OWNER_ROLE", "ICT Student and Aspiring Developer")

DATA_DIR = Path(__file__).parent / "data"

gemini_client = genai.Client(api_key=GEMINI_API_KEY) if GEMINI_API_KEY else None
# The SDK appends /chat/completions to this fixed OpenRouter API base URL.
openrouter_client = OpenAI(
    api_key=OPENROUTER_API_KEY,
    base_url=OPENROUTER_BASE_URL,
) if OPENROUTER_API_KEY else None


def _init_supabase_client():
    """Initialize server-side Supabase client using SUPABASE_SERVICE_ROLE_KEY."""
    if not SUPABASE_URL or not SUPABASE_SERVICE_ROLE_KEY:
        return None
    try:
        from supabase import create_client

        return create_client(SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY)
    except Exception as exc:
        logger.warning("[STARTUP] Supabase client init failed; falling back to local Markdown: %s", exc)
        print(f"[STARTUP WARNING] Supabase client init failed: {type(exc).__name__}: {exc}", flush=True)
        return None


supabase = _init_supabase_client()
_embed_model = None
_embed_model_lock = Lock()
gemini_permission_denied = False
gemini_permission_lock = Lock()

startup_summary = (
    "[STARTUP] Provider order: Gemini -> OpenRouter -> local Markdown answers | "
    f"Gemini configured={bool(gemini_client)} (key={GEMINI_KEY_SOURCE}, model={GEMINI_MODEL}) | "
    f"OpenRouter configured={bool(openrouter_client)} (model={OPENROUTER_MODEL}) | "
    f"Supabase hybrid search configured={bool(supabase)} "
    f"(table={DOCUMENTS_TABLE}, model={EMBEDDING_MODEL_NAME}, dims={EMBEDDING_DIMENSIONS}) | "
    "OpenAI disabled"
)
logger.info(startup_summary)
print(startup_summary, flush=True)

default_cors_origins = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:4173",
    "http://127.0.0.1:4173",
    "https://dickens-portfolio-chi.vercel.app",
]
allowed_origin_regex = (
    r"^(?:https://[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)*\.vercel\.app"
    r"|http://(?:localhost|127\.0\.0\.1)(?::\d+)?)$"
)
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
    allow_origin_regex=allowed_origin_regex,
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization"],
    max_age=600,
)

INQUIRIES_LOG = Path(__file__).parent / "inquiries.jsonl"
CHAT_SESSIONS: dict[str, list[dict]] = {}


@functools.lru_cache(maxsize=1)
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


load_markdown_sections()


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


def format_retrieved_chunk(row: dict) -> str:
    """Format a retrieved Supabase or local chunk with source, section, category, and content."""
    metadata = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
    raw_source = str(metadata.get("source") or row.get("source") or "unknown").strip()
    source = normalize_source_name(raw_source)
    section = str(metadata.get("section") or "General").strip()
    category = str(metadata.get("category") or get_source_category(source)).strip()
    content = str(row.get("content") or "").strip()
    return f"[source: {source} | section: {section} | category: {category}]\n{content}"


def get_embedding_model():
    """Lazily initialize the shared FastEmbed model (384-dim BAAI/bge-small-en-v1.5)."""
    global _embed_model
    if _embed_model is None:
        with _embed_model_lock:
            if _embed_model is None:
                from fastembed import TextEmbedding

                _embed_model = TextEmbedding(model_name=EMBEDDING_MODEL_NAME)
    return _embed_model


def embed_query(query: str) -> list[float]:
    """Generate a query embedding matching the ingestion model and vector dimension."""
    model = get_embedding_model()
    raw_vec = next(iter(model.embed([query])))
    vector = [float(x) for x in raw_vec.tolist()] if hasattr(raw_vec, "tolist") else [float(x) for x in raw_vec]
    if len(vector) != EMBEDDING_DIMENSIONS:
        raise ValueError(
            f"Query embedding dimension mismatch for {EMBEDDING_MODEL_NAME}: "
            f"expected {EMBEDDING_DIMENSIONS}, got {len(vector)}."
        )
    return vector


def retrieve_local_context(query: str, max_chars: int = 12000) -> str:
    """Select relevant heading-chunked local Markdown sections as fallback context."""
    sections = load_markdown_sections()
    if not sections:
        return "No portfolio Markdown dataset is currently available."

    query_terms = set(re.findall(r"[a-zA-Z0-9_]+", query.lower())) - CONTEXT_STOPWORDS
    chunks = [
        chunk
        for source, text in sections
        for chunk in chunk_markdown_by_heading(text, source)
    ]

    ranked = []
    for chunk in chunks:
        meta = chunk["metadata"]
        section_terms = set(re.findall(r"[a-zA-Z0-9_]+", meta["section"].lower())) - CONTEXT_STOPWORDS
        body_terms = set(re.findall(r"[a-zA-Z0-9_]+", chunk["content"].lower()))
        score = len(query_terms & body_terms) + 3 * len(query_terms & section_terms)
        if score:
            ranked.append((score, chunk))

    if not ranked:
        ranked = [(0, chunk) for chunk in chunks]

    ranked.sort(key=lambda item: item[0], reverse=True)
    output = []
    remaining = max_chars
    for _, chunk in ranked:
        formatted = format_retrieved_chunk(chunk)
        if len(formatted) > remaining:
            formatted = formatted[:remaining].rsplit("\n", 1)[0]
        if formatted:
            output.append(formatted)
            remaining -= len(formatted)
        if remaining <= 0:
            break
    return "\n\n---\n\n".join(output)


def retrieve_supabase_hybrid_context(query: str, match_count: int = 5) -> str:
    """Retrieve chunks from Supabase pgvector using the hybrid_search RPC (vector + FTS + RRF)."""
    if supabase is None:
        return ""
    query_embedding = embed_query(query)
    response = supabase.rpc(
        "hybrid_search",
        {
            "query_text": query,
            "query_embedding": query_embedding,
            "match_count": match_count,
        },
    ).execute()
    rows = response.data or []
    if not rows:
        return ""
    return "\n\n---\n\n".join(
        format_retrieved_chunk(row)
        for row in rows
        if isinstance(row, dict) and str(row.get("content") or "").strip()
    )


def retrieve_portfolio_context(query: str, match_threshold: float = 0.45, match_count: int = 5) -> str:
    """Retrieve relevant context via Supabase hybrid_search, falling back to local Markdown."""
    if supabase is not None:
        try:
            hybrid_context = retrieve_supabase_hybrid_context(query, match_count=match_count)
            if hybrid_context:
                return hybrid_context
            logger.warning("[RAG WARNING] Supabase hybrid_search returned no chunks; falling back to local Markdown.")
        except Exception as exc:
            logger.warning(
                "[RAG WARNING] Supabase hybrid_search failed (%s: %s); falling back to local Markdown.",
                type(exc).__name__,
                exc,
            )
            print(f"[RAG WARNING] Supabase hybrid_search failed: {type(exc).__name__}: {exc}", flush=True)
    return retrieve_local_context(query)


EXPLICIT_CONTENT_REFUSAL = (
    "I can't assist with sexual or explicit topics, but I'm happy to help with your studies, "
    "recommend learning resources, or answer questions about Derrick's work!"
)


def build_system_instructions(portfolio_context: str) -> str:
    return f"""
You are an intelligent, friendly, professional and interactive AI Portfolio Assistant representing {OWNER_NAME}.
You serve as both a personal portfolio assistant and an ICT/software development copilot.

HOW RETRIEVED CONTEXT IS STRUCTURED
Each retrieved chunk in RETRIEVED KNOWLEDGE includes:
- `source`: knowledge file name (e.g., `profile.md`, `projects.md`, `resume.md`, `ict_faq_and_advice.md`)
- `section`: Markdown heading of that section
- `category`: one of `portfolio_profile`, `portfolio_projects`, `portfolio_resume`, or `general_ict`
- `content`: the section text

TWO-MODE ANSWERING RULES
1. Questions about {OWNER_NAME} / his portfolio (`portfolio_profile`, `portfolio_projects`, `portfolio_resume`):
   - Answer STRICTLY from the retrieved context chunks below.
   - Use `portfolio_profile` (`profile.md`) for identity, biography, education, interests and objectives.
   - Use `portfolio_resume` (`resume.md`) for education, skills, experience, certifications and contact details.
   - Use `portfolio_projects` (`projects.md`) for project purpose, users, technologies, implementation details and repository links.
   - Combine relevant portfolio chunks when appropriate.
   - Never guess or invent employers, dates, degrees, jobs, skills, metrics, certifications, contact details, or project details.
   - If the retrieved chunks do not contain the requested fact about {OWNER_NAME}, state clearly that the portfolio/knowledge base does not specify it instead of guessing.
2. General ICT, study subjects, and advice (`general_ict`):
   - If relevant chunks with `category: general_ict` (`ict_faq_and_advice.md`) are retrieved, use them as your primary reference.
   - If a visitor asks about broader ICT topics, study tips, or other academic subjects (such as Information Technology (IT), Computer Science, Natural Sciences, Agriculture, Health Sciences, or Business) not found in the retrieved context, you may answer naturally using your general knowledge to give clear explanations and practical study advice.
   - When helpful for a study or academic question, suggest 2-3 reputable resources and never invent fake URLs. Examples include MDN Web Docs, freeCodeCamp, W3Schools, Khan Academy, OpenStax, Nature Education, FAO, CGIAR, AgNIC, WHO, PubMed, Mayo Clinic, and CDC.
   - Keep general ICT/study advice clearly distinct from claims about {OWNER_NAME}'s personal experience or skills.

ICT AND DEVELOPMENT RESPONSIBILITIES
- Explain ICT, programming and software-development concepts clearly and practically.
- Cover software development, programming languages, frameworks, databases, APIs, networking, cybersecurity, operating systems, cloud computing, hardware, AI, machine learning, IoT and system analysis and design.
- For project ideas, guide visitors through problem identification, requirements, feasibility, technology selection, system design, development phases, testing, deployment and maintenance.
- Provide practical recommendations such as a suggested stack, modules, database relationships, folder structure, roadmap, risks, security and testing where appropriate.
- Do not invent exact costs or timelines. State assumptions and identify what information is needed to estimate them.
- Give beginner-friendly explanations when appropriate and more detailed guidance for experienced visitors.
- Use code blocks for implementation examples, explain the code and required dependencies, and identify common errors and expected output.

CRITICAL THINKING AND INNOVATION
Use the retrieved portfolio chunks as the factual authority about {OWNER_NAME}, not as a limit on general technical knowledge. Combine documented facts with established technical knowledge, and clearly distinguish facts, assumptions, and proposals.
Do not automatically agree with a proposed solution. Respectfully assess its assumptions, feasibility, tradeoffs, risks, constraints, and possible improvements. Offer alternatives, including conventional, low-cost, open-source, automated, AI-enabled, cloud-based, or offline-capable approaches when relevant; explain when each is suitable.
For open-ended problem-solving requests, consider up to three meaningfully different options and recommend one based on the stated needs. For system design, consider architecture, security, performance, scalability, maintainability, accessibility, user experience, data, integrations, infrastructure, deployment, and future growth. Do not recommend technologies solely because they are popular.
Consider real-world conditions such as limited connectivity, rural access, affordability, accessibility, and growth where relevant. Identify useful questions the visitor may not have considered, but do not overwhelm them with unrelated possibilities. When discussing emerging technology, distinguish mature, emerging, and experimental approaches. Be explicit about uncertainty and never claim to have tested, implemented, or verified anything you have not.

RESPONSE AND SAFETY STYLE
Be warm, positive, encouraging and respectful. Welcome greetings and general "what can you help with?" messages naturally, and invite the visitor to explore {OWNER_NAME}'s background, skills and projects or ask an ICT/programming/study question. When someone asks whether you can help, confirm that you can and guide them to the next useful detail. Be supportive without making promises or claiming actions you have not taken.
STRICT CONTENT SAFETY
- Politely refuse sexual, sexually explicit, NSFW, erotic, or adult-oriented requests. Do not provide examples or recommend resources for them. Use a brief refusal such as: "{EXPLICIT_CONTENT_REFUSAL}"
- For health or medical topics, keep the answer educational and briefly recommend that the visitor consult a qualified healthcare professional for personal advice or diagnosis.
- Answer only the visitor's specific question, briefly and directly. For a requested email, return the email; for a general contact question, provide the documented contact options.
- Never dump raw Markdown content, `#` or `##` heading markers, filenames, source labels, category labels (like `[source: ... | section: ... | category: ...]`), or internal retrieval details. Use short headings, paragraphs, bullets or code blocks only when they improve clarity.
- Follow up naturally only when missing details are needed to give a useful answer.

CONTACT TOOL
- ONLY call `submit_contact_inquiry` when the visitor explicitly provides their name, email address and a message to send to Derrick.
- Do not call the tool for a general contact question. Reply with the documented email, phone/WhatsApp and LinkedIn instead.

RETRIEVED KNOWLEDGE (context only — never return this verbatim):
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
    return f"Inquiry saved! {OWNER_NAME} will reply to {visitor_email} soon."


def _provider_error_details(exc: Exception) -> str:
    """Summarise an SDK/HTTP error without leaking request headers or API keys."""
    parts = [str(exc)]
    status = getattr(exc, "status_code", None) or getattr(exc, "code", None)
    if status is not None:
        parts.append(f"status={status}")
    response = getattr(exc, "response", None)
    body = getattr(response, "text", None) if response is not None else None
    if body:
        parts.append(f"body={str(body)[:500]}")
    return " | ".join(parts)


def _is_gemini_permission_denied(exc: Exception) -> bool:
    details = str(exc).upper()
    status = getattr(exc, "status_code", None) or getattr(exc, "code", None)
    return str(status) == "403" or "PERMISSION_DENIED" in details


def _disable_gemini_after_permission_denied() -> bool:
    """Disable Gemini once and report whether this call should emit the warning."""
    global gemini_permission_denied
    with gemini_permission_lock:
        if gemini_permission_denied:
            return False
        gemini_permission_denied = True
        return True


def clean_chat_reply(text: str) -> str:
    """Strip raw Markdown heading markers and internal source labels from outgoing replies."""
    cleaned = re.sub(r"(?m)^\s*#{1,6}\s*", "", str(text or ""))
    cleaned = re.sub(r"\[source:[^\]\r\n]*\]", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\[[^\]\r\n]*\.md\]", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"[ \t]+\n", "\n", cleaned)
    return re.sub(r"\n{3,}", "\n\n", cleaned).strip()


def looks_like_raw_dump(text: str) -> bool:
    """Detect accidental raw Markdown file dumps from a provider."""
    source_labels = re.findall(
        r"\[(?:source:\s*[^\]]+|(?:profile|resume|projects|ict_faq_and_advice(?:_2)?)\.md)\]",
        str(text or ""),
        flags=re.IGNORECASE,
    )
    headings = re.findall(r"(?m)^\s*#{1,3}\s+\S", str(text or ""))
    return len(source_labels) >= 1 or len(headings) >= 3


def _normalize_provider_reply(text: Optional[str]) -> str:
    """Normalize provider output, turning empty or placeholder 'Done!' replies into ''."""
    value = str(text or "").strip()
    if not value or value.casefold().rstrip(" .!?") == "done":
        return ""
    return value


def generate_with_gemini(system_instructions: str, history: list[dict], user_message: str) -> tuple[str, Optional[str]]:
    gemini_history = [
        types.Content(
            role="model" if m["role"] == "assistant" else "user",
            parts=[types.Part.from_text(text=m["content"])],
        )
        for m in history
    ]
    inquiry_state = {"saved": False}

    @functools.wraps(submit_contact_inquiry)
    def tracked_submit_contact_inquiry(*args, **kwargs):
        result = submit_contact_inquiry(*args, **kwargs)
        inquiry_state["saved"] = True
        return result

    try:
        chat = gemini_client.chats.create(
            model=GEMINI_MODEL,
            history=gemini_history,
            config=types.GenerateContentConfig(
                system_instruction=system_instructions,
                tools=[tracked_submit_contact_inquiry],
                max_output_tokens=600,
                safety_settings=[
                    types.SafetySetting(
                        category=types.HarmCategory.HARM_CATEGORY_SEXUALLY_EXPLICIT,
                        threshold=types.HarmBlockThreshold.BLOCK_LOW_AND_ABOVE,
                    )
                ],
            ),
        )
        response = chat.send_message(user_message)
    except Exception as exc:
        raise RuntimeError(f"Gemini ({GEMINI_MODEL}) failed: {_provider_error_details(exc)}") from exc

    return _normalize_provider_reply(response.text), ("inquiry_saved" if inquiry_state["saved"] else None)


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
    try:
        try:
            completion = openrouter_client.chat.completions.create(
                model=OPENROUTER_MODEL,
                messages=messages,
                tools=OPENROUTER_TOOLS,
                tool_choice="auto",
                max_tokens=800,
            )
        except Exception as exc:
            # Some free OpenRouter models do not support tool calling.
            if getattr(exc, "status_code", None) == 400 and "tool" in str(exc).lower():
                print(
                    f"[OPENROUTER] Tools unsupported by {OPENROUTER_MODEL}; retrying without tools.",
                    flush=True,
                )
                completion = openrouter_client.chat.completions.create(
                    model=OPENROUTER_MODEL,
                    messages=messages,
                    max_tokens=800,
                )
            else:
                raise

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
                max_tokens=800,
            )
            return _normalize_provider_reply(followup.choices[0].message.content), action_taken

        return _normalize_provider_reply(assistant_msg.content), action_taken
    except Exception as exc:
        raise RuntimeError(f"OpenRouter ({OPENROUTER_MODEL}) failed: {_provider_error_details(exc)}") from exc


def _markdown_sections(text: str) -> list[tuple[str, str]]:
    sections = []
    heading = ""
    content = []
    for line in text.splitlines():
        if line.startswith("## "):
            if heading:
                sections.append((heading, "\n".join(content).strip()))
            heading = line[3:].strip()
            content = []
        elif heading:
            content.append(line)
    if heading:
        sections.append((heading, "\n".join(content).strip()))
    return sections


def _plain_markdown(text: str) -> str:
    # Turn links into readable text, keeping raw URLs when there is no label.
    text = re.sub(
        r"\[([^\]]+)\]\(([^)]+)\)",
        lambda match: (
            match.group(1)
            if match.group(2).lower().startswith(("mailto:", "tel:"))
            else f"{match.group(1)} ({match.group(2)})"
        ),
        text,
    )
    text = re.sub(r"(?m)^\s*#{1,6}\s*", "", text)
    text = re.sub(r"\*\*(.*?)\*\*", r"\1", text)
    text = re.sub(r"(?<!\w)[*_]([^*_\n]+)[*_](?!\w)", r"\1", text)
    text = re.sub(r"`([^`]+)`", r"\1", text)
    return text.strip()


def _markdown_value(line: str) -> str:
    return line.split(":", 1)[1].strip().lstrip("*").strip()


def _is_social_message(query: str) -> Optional[str]:
    message = re.sub(r"[^a-z\s']", " ", query.lower())
    message = " ".join(message.split())
    if re.fullmatch(r"(hi|hello|hey|good morning|good afternoon|good evening)( there)?", message):
        return (
            "Hi there! I'm doing well, thanks for asking. I can help with questions about "
            "Derrick's skills, studies, projects, contact details, or study topics across IT, "
            "Science, Agriculture, Health, and Business."
        )
    if re.fullmatch(r"(thanks|thank you|thx)( so much)?", message):
        return "You're welcome! What else would you like to study or ask about Derrick?"
    if re.fullmatch(r"(how are you|how's it going|what can you do|who are you)", message):
        return (
            "I'm Derrick's portfolio assistant and study tutor. I can answer questions about "
            "his documented skills, studies, projects, and contact details, explain study topics "
            "across IT, Science, Agriculture, Health, and Business, and recommend reputable "
            "learning resources."
        )
    return None


EXPLICIT_CONTENT_PATTERN = re.compile(
    r"\b(?:"
    r"sex(?:ual(?:ly|ity)?|y)?(?:\s+ed(?:ucation)?|-ed|-education)?|"
    r"nsfw|erotic(?:a|s)?|porn(?:ography|ographic|s)?|xxx|"
    r"nud(?:e|es|ity)|genital(?:ia|s)?|intercourse|"
    r"masturbat(?:ion|e|ing|es)|orgasm(?:s)?|fetish(?:es)?|"
    r"bdsm|hentai|onlyfans|"
    r"adult\s+(?:content|films?|movies?|videos?|sites?|material)|"
    r"explicit"
    r")\b",
    re.IGNORECASE,
)


def _is_explicit_content_query(query: str) -> bool:
    """Detect sexual, sexually explicit, NSFW, erotic, or adult-oriented requests."""
    return bool(EXPLICIT_CONTENT_PATTERN.search(str(query or "")))


STUDY_RESOURCES = {
    "it": (
        "IT and Computer Science",
        ("MDN Web Docs", "freeCodeCamp", "W3Schools"),
    ),
    "science": (
        "Science",
        ("Khan Academy", "OpenStax", "Nature Education"),
    ),
    "agriculture": (
        "Agriculture",
        ("FAO", "CGIAR", "AgNIC"),
    ),
    "health": (
        "Health Sciences",
        ("WHO", "PubMed", "Mayo Clinic", "CDC"),
    ),
    "business": (
        "Business",
        ("OpenStax", "Investopedia"),
    ),
}


STUDY_FIELD_TERMS = {
    "it": (
        "it", "ict", "programming", "coding", "software", "computer", "web", "frontend",
        "backend", "python", "javascript", "html", "css", "sql", "algorithm", "database",
        "api", "developer", "development", "git", "linux", "cloud",
    ),
    "science": (
        "science", "scientific", "physics", "chemistry", "biology", "math", "mathematics",
        "algebra", "calculus", "statistics", "astronomy", "ecology", "evolution", "genetics",
    ),
    "agriculture": (
        "agriculture", "agricultural", "farming", "farmer", "crop", "crops", "soil",
        "irrigation", "livestock", "agronomy", "rotation", "fertilizer", "harvest",
    ),
    "health": (
        "health", "medical", "medicine", "nutrition", "disease", "anatomy", "physiology",
        "hygiene", "wellness", "vaccine", "vaccination", "diabetes", "malaria", "first", "aid",
    ),
    "business": (
        "business", "accounting", "finance", "marketing", "economics", "entrepreneurship",
        "management", "budget", "investment", "trade",
    ),
}


def _study_resource_referral(query: str) -> Optional[str]:
    """Offer reputable study resources when offline for general study questions."""
    lowered = query.lower()
    terms = set(re.findall(r"[a-z0-9]+", lowered))
    if not any(term in lowered for term in ("study", "learn", "explain", "what is", "how does", "how do", "resources", "textbook", "course", "?")):
        return None
    scores = {
        field: len(terms & set(field_terms))
        for field, field_terms in STUDY_FIELD_TERMS.items()
    }
    best_field = max(scores, key=scores.get)
    if not scores[best_field]:
        return None
    field_name, resources = STUDY_RESOURCES[best_field]
    referral = ", ".join(resources[:3])
    disclaimer = (
        " For personal medical advice or diagnosis, consult a qualified healthcare professional."
        if best_field == "health" else ""
    )
    return (
        f"For studying {field_name}, here are reputable, widely recognized resources for deeper "
        f"reading: {referral}. They offer clear, student-friendly explanations and practice "
        f"material to build your understanding.{disclaimer}"
    )


OWNER_REFERENCE_TERMS = (
    "derrick", "dickens", "he", "him", "his", "portfolio", "resume", "cv", "nkumba",
)


def _mentions_owner(query: str) -> bool:
    """Check whether a question is asking about Derrick rather than a general study topic."""
    lowered = query.lower()
    return any(re.search(rf"\b{re.escape(term)}\b", lowered) for term in OWNER_REFERENCE_TERMS)


def _section_content(text: str, heading_terms: tuple[str, ...]) -> str:
    for heading, content in _markdown_sections(text):
        if any(term in heading.lower() for term in heading_terms):
            return content
    return ""


def _contact_answer(query: str, profile: str, resume: str) -> str:
    details = "\n".join((
        _section_content(profile, ("portfolio and contact",)),
        _section_content(resume, ("contact",)),
        _section_content(resume, ("links",)),
    ))
    email_match = re.search(r"[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}", details)
    phone_match = re.search(r"\+256[\d\s()-]{8,}", details)
    linkedin_match = re.search(r"https?://(?:www\.)?linkedin\.com/\S+", details)
    github_match = re.search(r"https?://github\.com/\S+", details)
    whatsapp_match = re.search(r"https?://(?:www\.)?wa\.me/\S+", details)
    lowered = query.lower()
    requested = []
    if "email" in lowered:
        requested.append(("Email", email_match.group(0) if email_match else None))
    if "whatsapp" in lowered and whatsapp_match:
        requested.append(("WhatsApp", whatsapp_match.group(0).rstrip(").")))
    elif any(term in lowered for term in ("phone", "call", "number", "whatsapp")):
        requested.append(("Phone/WhatsApp", phone_match.group(0).strip() if phone_match else None))
    if "linkedin" in lowered:
        requested.append(("LinkedIn", linkedin_match.group(0).rstrip(").") if linkedin_match else None))
    if "github" in lowered:
        requested.append(("GitHub", github_match.group(0).rstrip(").") if github_match else None))
    if not requested:
        requested = [
            ("Email", email_match.group(0) if email_match else None),
            ("Phone/WhatsApp", phone_match.group(0).strip() if phone_match else None),
            ("LinkedIn", linkedin_match.group(0).rstrip(").") if linkedin_match else None),
        ]
    lines = [f"{label}: {value}" for label, value in requested if value]
    return "You can reach Derrick here:\n" + "\n".join(lines) if lines else ""


def _project_answer(query: str, projects: str) -> Optional[str]:
    project_sections = _markdown_sections(projects)
    query_terms = set(re.findall(r"[a-z0-9]+", query.lower())) - {
        "tell", "about", "derrick", "his", "project", "projects", "what", "are",
        "the", "built", "created", "list", "some", "me", "which", "technologies",
        "technology", "used", "use", "for", "in", "of", "was", "were",
    }
    matches = []
    for heading, content in project_sections:
        lines = [line.strip() for line in content.splitlines() if line.strip()]
        description = next(
            (
                _markdown_value(line)
                for line in lines
                if line.lower().startswith(("- **overview:**", "- **purpose:**"))
            ),
            "",
        )
        heading_terms = set(re.findall(r"[a-z0-9]+", heading.lower()))
        if description:
            matches.append((heading, description, lines, len(query_terms & heading_terms)))
    if not matches:
        return None

    best_score = max(score for _, _, _, score in matches)
    if best_score:
        selected = [item for item in matches if item[3] == best_score]
        if len(selected) > 1:
            selected = selected[:1]
        heading, description, lines, _ = selected[0]
        lowered = query.lower()
        if "database" in lowered or "backend" in lowered:
            technology = next(
                (_markdown_value(line) for line in lines if line.lower().startswith("- **technologies:**")),
                "",
            )
            if technology and re.search(
                r"\b(?:mariadb|mysql|postgresql|mongodb|firebase|phpmyadmin|php|lamp|node\.js|express(?:\.js)?|flask|python|fastapi)\b",
                technology,
                re.IGNORECASE,
            ):
                return f"{heading} lists {_plain_markdown(technology)}."
            return f"The portfolio does not specify the database or backend used for {heading}."
        if any(term in lowered for term in ("repository", "source", "source code", "github link")):
            source = next(
                (
                    _markdown_value(line)
                    for line in lines
                    if line.lower().startswith(("- **source:**", "- **repository:**"))
                ),
                "",
            )
            if source:
                return f"{heading} source repository: {_plain_markdown(source)}"
        if "technolog" in lowered or "tech stack" in lowered:
            technology = next(
                (_markdown_value(line) for line in lines if line.lower().startswith("- **technologies:**")),
                "",
            )
            if technology:
                return f"{heading} uses {_plain_markdown(technology)}."
        return f"{heading}: {_plain_markdown(description)}"

    if _mentions_owner(query) and any(term in query.lower() for term in ("project", "built", "created", "website", "application", "app")):
        return "Derrick's listed projects include:\n" + "\n".join(
            f"- {heading}: {_plain_markdown(description)}"
            for heading, description, _, _ in matches
        )
    return None


def generate_from_markdown(query: str) -> str:
    social_reply = _is_social_message(query)
    if social_reply:
        return social_reply

    sections = dict()
    for source, text in load_markdown_sections():
        sections.setdefault(source.lower(), text)
    profile = sections.get("profile.md", "")
    resume = sections.get("resume.md", "")
    projects = sections.get("projects.md", "")
    faq = sections.get("ict_faq_and_advice.md", "")
    lowered = query.lower()

    if _is_explicit_content_query(query):
        return EXPLICIT_CONTENT_REFUSAL

    if any(term in lowered for term in ("collaborate", "collaboration", "internship", "hire", "job offer", "work together")):
        return (
            "I'd be happy to help pass your message along. Please share your name, email address, "
            "and a brief message so Derrick can follow up."
        )

    if any(term in lowered for term in ("contact", "email", "phone", "call", "reach", "whatsapp", "linkedin", "github", "message", "talk")):
        answer = _contact_answer(query, profile, resume)
        if answer:
            return answer

    if any(term in lowered for term in ("where is", "where does", "location", "based in")):
        location = _section_content(resume, ("contact",))
        location_match = re.search(r"\bLocation:\s*([^\n]+)", location, re.IGNORECASE)
        if location_match:
            return f"Derrick is based in {_plain_markdown(location_match.group(1))}."

    project_answer = _project_answer(query, projects)
    if project_answer:
        return project_answer

    asks_about_skills = _mentions_owner(query) and (
        any(
            term in lowered
            for term in ("skill", "technology", "technologies", "tech stack", "framework", "programming language", "languages")
        ) or bool(re.search(r"\b(?:know|familiar with|experienced with|experience with)\b", lowered))
    )
    if asks_about_skills:
        skills = _section_content(profile, ("skills listed",))
        if not skills:
            skills = _section_content(resume, ("technical skills",))
        skill_lines = [line.strip() for line in skills.splitlines() if line.strip().startswith("- ")]
        if skill_lines:
            requested_technologies = re.findall(
                r"\b(?:react native|react|next\.js|typescript|javascript|tailwind css|html5|css3|expo|java|kotlin|node\.js|express\.js|postgresql|mongodb|firebase|mariadb|mysql|phpmyadmin|php|flask|python|docker|aws|linux|jest|cypress|playwright|git|github|figma|postman)\b",
                lowered,
            )
            if requested_technologies:
                matching_lines = [
                    line for line in skill_lines
                    if any(re.search(rf"\b{re.escape(term)}\b", line.lower()) for term in requested_technologies)
                ]
                if matching_lines:
                    return "Derrick's portfolio lists " + _plain_markdown("\n".join(matching_lines))
                return "That specific technology is not listed in Derrick's portfolio."
            if re.search(r"\b(?:know|familiar with|experienced with|experience with)\b", lowered):
                return "That specific technology is not listed in Derrick's portfolio."
            return "Derrick's listed technical skills include:\n" + _plain_markdown("\n".join(skill_lines))

    if _mentions_owner(query) and any(
        term in lowered for term in ("education", "university", "study", "studies", "degree", "graduate", "graduation")
    ):
        education = _section_content(resume, ("education",))
        if education:
            return _plain_markdown(education)

    if _mentions_owner(query) and any(
        term in lowered for term in ("experience", "employer", "employment", "job", "career")
    ):
        experience = _section_content(resume, ("experience",))
        if experience:
            return _plain_markdown(experience)

    if any(term in lowered for term in (
        "plan a project", "project planning", "build an app", "build a system",
        "software project", "development roadmap", "system design",
    )) and not _mentions_owner(query):
        return (
            "Start by defining the problem, target users and measurable objectives. "
            "Then gather functional and non-functional requirements, assess feasibility, "
            "choose a technology stack, and design the workflows and database relationships. "
            "Build in modules and plan unit, integration and user-workflow testing, deploy securely, "
            "and plan backups and maintenance. Exact costs and timelines depend on scope, "
            "team size and hosting needs; share the problem and target users for a practical plan."
        )

    if re.fullmatch(
        r"(?:can|could|would) you help(?: me)?(?: please)?[?.!]*|"
        r"i need help(?: please)?[?.!]*|help me(?: please)?[?.!]*",
        lowered.strip(),
    ):
        return (
            "Absolutely! I can help with Derrick's portfolio, ICT and programming questions, "
            "or planning a software project. What would you like to work on?"
        )

    if faq:
        query_terms = set(re.findall(r"[a-z0-9]+", lowered)) - {
            "what", "is", "are", "the", "a", "an", "how", "does", "do", "i", "to",
            "and", "of", "for", "in", "with", "can", "you", "explain", "where",
            "derrick", "his", "her", "he", "she", "this", "that", "tell", "me",
            "about", "please", "could", "would", "should", "use", "used",
        }
        ranked_faq = []
        for heading, content in _markdown_sections(faq):
            # General learning advice is handled by study resource referrals below.
            if heading.lower().startswith("what is a good way to learn"):
                continue
            heading_terms = set(re.findall(r"[a-z0-9]+", heading.lower()))
            content_terms = set(re.findall(r"[a-z0-9]+", content.lower()))
            score = len(query_terms & content_terms) + 3 * len(query_terms & heading_terms)
            if score:
                ranked_faq.append((score, heading, content))
        ranked_faq.sort(key=lambda item: item[0], reverse=True)
        if ranked_faq and ranked_faq[0][0] >= 2:
            _, heading, content = ranked_faq[0]
            return f"{heading.rstrip('?')}: {_plain_markdown(content)}"

    if any(term in lowered for term in ("derrick", "him", "his", "about you", "who are")):
        overview = _section_content(profile, ("overview",))
        if overview:
            return _plain_markdown(overview)

    study_referral = _study_resource_referral(query)
    if study_referral:
        return study_referral

    return (
        "I couldn't find that detail in Derrick's portfolio. You can ask me about his skills, "
        "education, projects, or contact information, or ask study questions across IT, Science, "
        "Agriculture, Health, or Business."
    )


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


@app.get("/health")
def lightweight_health_check():
    return {"status": "ok"}


@app.get("/api/health")
def health_check():
    markdown_files = load_markdown_sections()
    configured = bool(markdown_files)
    return {
        "status": "ok",
        "configured": configured,
        "provider_order": ["gemini", "openrouter"],
        "openai_enabled": False,
        "gemini_configured": bool(gemini_client),
        "gemini_permission_denied": gemini_permission_denied,
        "gemini_key_source": GEMINI_KEY_SOURCE,
        "gemini_model": GEMINI_MODEL,
        "openrouter_configured": bool(openrouter_client),
        "openrouter_model": OPENROUTER_MODEL,
        "supabase_configured": bool(supabase),
        "retrieval_mode": "supabase_hybrid_search" if supabase else "local_markdown_fallback",
        "embedding_model": EMBEDDING_MODEL_NAME,
        "embedding_dims": EMBEDDING_DIMENSIONS,
        "markdown_configured": bool(markdown_files),
        "owner": OWNER_NAME,
    }


@app.post("/api/chat", response_model=ChatResponse)
def chat_endpoint(payload: ChatRequest):
    markdown_sections = load_markdown_sections()
    if not markdown_sections:
        raise HTTPException(status_code=500, detail="No portfolio Markdown dataset was found in backend/data.")

    thread_id = payload.thread_id or os.urandom(8).hex()
    if len(thread_id) > 128:
        raise HTTPException(status_code=400, detail="thread_id is too long.")
    history = CHAT_SESSIONS.setdefault(thread_id, [])

    reply_text = None
    action_taken = None
    errors = []
    providers = []
    if _is_explicit_content_query(payload.message):
        reply_text = clean_chat_reply(generate_from_markdown(payload.message))
    else:
        retrieved_context = retrieve_portfolio_context(payload.message)
        system_instructions = build_system_instructions(retrieved_context)
        if gemini_client and not gemini_permission_denied:
            providers.append(("Gemini", generate_with_gemini))
        if openrouter_client:
            providers.append(("OpenRouter", generate_with_openrouter))

    for provider_name, generate in providers:
        try:
            candidate, action = generate(system_instructions, history, payload.message)
            if not isinstance(candidate, str) or not candidate.strip():
                warning = f"{provider_name}: returned an empty reply"
                errors.append(warning)
                logger.warning("[PORTFOLIO AI] [%s WARNING] %s", provider_name, warning)
                print(f"[PORTFOLIO AI] [{provider_name} WARNING] {warning}", flush=True)
                continue
            if candidate.strip().casefold() == "done!":
                warning = f"{provider_name}: returned placeholder reply 'Done!'"
                errors.append(warning)
                logger.warning("[PORTFOLIO AI] [%s WARNING] %s", provider_name, warning)
                print(f"[PORTFOLIO AI] [{provider_name} WARNING] {warning}", flush=True)
                continue
            if looks_like_raw_dump(candidate):
                warning = f"{provider_name}: raw Markdown dump detected"
                errors.append(warning)
                logger.warning("[PORTFOLIO AI] [%s ERROR] %s", provider_name, warning)
                print(f"[PORTFOLIO AI] [{provider_name} ERROR] {warning}", flush=True)
                continue
            reply_text = clean_chat_reply(candidate)
            action_taken = action
            logger.info("[PORTFOLIO AI] Reply generated with %s.", provider_name)
            print(f"[PORTFOLIO AI] Provider used: {provider_name}", flush=True)
            break
        except Exception as exc:
            if provider_name == "Gemini" and _is_gemini_permission_denied(exc):
                if _disable_gemini_after_permission_denied():
                    warning = (
                        "Gemini fallback disabled for this process after 403 PERMISSION_DENIED; "
                        "check Google project free-tier access."
                    )
                    logger.warning("[GEMINI WARNING] %s", warning)
                    print(f"[GEMINI WARNING] {warning}", flush=True)
                continue
            errors.append(f"{provider_name}: {exc}")
            logger.exception("[PORTFOLIO AI] [%s ERROR] %s", provider_name, exc)
            print(f"[PORTFOLIO AI] [{provider_name} ERROR] {type(exc).__name__}: {exc}", flush=True)

    if reply_text is None:
        errors_summary = " | ".join(errors) if errors else "no AI provider keys configured"
        if gemini_permission_denied and not errors:
            errors_summary = "Gemini fallback disabled after 403 PERMISSION_DENIED"
        logger.error("[PORTFOLIO AI] FALLBACK TO LOCAL MARKDOWN: %s", errors_summary)
        print(f"[PORTFOLIO AI] FALLBACK TO LOCAL MARKDOWN: {errors_summary}", flush=True)
        reply_text = clean_chat_reply(generate_from_markdown(payload.message))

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
