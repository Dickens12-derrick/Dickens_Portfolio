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
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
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
2. Answer ONLY the visitor's specific question, briefly and directly, usually in one or two sentences. Include only the details requested: for example, give only the email when asked for an email, and provide contact options when asked generally how to contact {OWNER_NAME}. Never add unrelated facts or dump whole documents.
3. NEVER dump raw Markdown file contents, `#` or `##` heading markers, filenames, source labels like [profile.md], or internal retrieval details into the reply. Use plain sentences or simple bullets instead of Markdown headings.
4. The current local Markdown dataset is authoritative if it conflicts with older vector-search results. If a detail is not documented, say the portfolio does not specify it instead of guessing. General ICT questions may be answered from the ICT advice in the knowledge.
5. When someone wants to hire, collaborate, or reach out, ask for their name, email, and message if missing, then call `submit_contact_inquiry`.
6. Respond briefly and naturally to greetings, thanks, and casual conversation without adding unrelated portfolio information. For a simple greeting like "Hi", give a brief greeting; invite the visitor to ask about {OWNER_NAME} or general ICT topics only when appropriate.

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
    """Strip raw Markdown heading markers and source labels from outgoing replies."""
    cleaned = re.sub(r"(?m)^\s*#{1,6}\s*", "", str(text or ""))
    cleaned = re.sub(r"\[[^\]\r\n]*\.md\]", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"[ \t]+\n", "\n", cleaned)
    return re.sub(r"\n{3,}", "\n\n", cleaned).strip()


def looks_like_raw_dump(text: str) -> bool:
    """Detect accidental raw Markdown file dumps from a provider."""
    source_labels = re.findall(
        r"\[(?:profile|resume|projects|ict_faq_and_advice)\.md\]",
        str(text or ""),
        flags=re.IGNORECASE,
    )
    headings = re.findall(r"(?m)^\s*#{1,3}\s+\S", str(text or ""))
    return len(source_labels) >= 1 or len(headings) >= 3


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
            ),
        )
        response = chat.send_message(user_message)
    except Exception as exc:
        raise RuntimeError(f"Gemini ({GEMINI_MODEL}) failed: {_provider_error_details(exc)}") from exc

    return response.text or "Done!", ("inquiry_saved" if inquiry_state["saved"] else None)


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
            )
            return followup.choices[0].message.content or "Done!", action_taken

        return assistant_msg.content or "Done!", action_taken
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
            "Derrick's skills, studies, projects, contact details, or general ICT topics."
        )
    if re.fullmatch(r"(thanks|thank you|thx)( so much)?", message):
        return "You're welcome! What else would you like to know about Derrick or ICT?"
    if re.fullmatch(r"(how are you|how's it going|what can you do|who are you)", message):
        return (
            "I'm Derrick's portfolio assistant. I can answer questions about his documented "
            "skills, studies, projects, and contact details, as well as general ICT topics."
        )
    return None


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

    if any(term in query.lower() for term in ("project", "built", "created", "website", "application", "app")):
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

    asks_about_skills = any(
        term in lowered
        for term in ("skill", "technology", "technologies", "tech stack", "framework", "programming language", "languages")
    ) or bool(re.search(r"\b(?:know|familiar with|experienced with|experience with)\b", lowered))
    if asks_about_skills:
        skills = _section_content(profile, ("skills listed",))
        if not skills:
            skills = _section_content(resume, ("technical skills",))
        skill_lines = [line.strip() for line in skills.splitlines() if line.strip().startswith("- ")]
        if skill_lines:
            requested_technologies = re.findall(
                r"\b(?:react native|react|next\.js|typescript|javascript|tailwind css|html5|css3|expo|java|kotlin|node\.js|express\.js|postgresql|mongodb|firebase|flask|python|docker|aws|linux|jest|cypress|playwright|git|github|figma|postman)\b",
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

    if any(term in lowered for term in ("education", "university", "study", "studies", "degree", "graduate", "graduation")):
        education = _section_content(resume, ("education",))
        if education:
            return _plain_markdown(education)

    if any(term in lowered for term in ("experience", "employer", "employment", "job", "career")):
        experience = _section_content(resume, ("experience",))
        if experience:
            return _plain_markdown(experience)

    if faq:
        query_terms = set(re.findall(r"[a-z0-9]+", lowered)) - {
            "what", "is", "are", "the", "a", "an", "how", "does", "do", "i", "to",
            "and", "of", "for", "in", "with", "can", "you", "explain", "where",
            "derrick", "his", "her", "he", "she", "this", "that", "tell", "me",
            "about", "please", "could", "would", "should", "use", "used",
        }
        ranked_faq = []
        for heading, content in _markdown_sections(faq):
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

    return (
        "I couldn't find that detail in Derrick's portfolio. You can ask me about his skills, "
        "education, projects, or contact information, or ask a general ICT question."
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


@app.get("/api/health")
def health_check():
    markdown_files = load_markdown_sections()
    configured = bool(markdown_files)
    return {
        "status": "ok",
        "configured": configured,
        "provider_order": ["openrouter", "gemini"],
        "openai_enabled": False,
        "gemini_configured": bool(gemini_client),
        "gemini_permission_denied": gemini_permission_denied,
        "gemini_key_source": GEMINI_KEY_SOURCE,
        "gemini_model": GEMINI_MODEL,
        "openrouter_configured": bool(openrouter_client),
        "openrouter_model": OPENROUTER_MODEL,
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
    providers = []
    if openrouter_client:
        providers.append(("OpenRouter", generate_with_openrouter))
    if gemini_client and not gemini_permission_denied:
        providers.append(("Gemini", generate_with_gemini))

    for provider_name, generate in providers:
        try:
            candidate, action = generate(system_instructions, history, payload.message)
            if not isinstance(candidate, str) or not candidate.strip():
                raise ValueError("provider returned an empty reply")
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
