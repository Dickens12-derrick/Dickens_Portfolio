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
1. Ground factual claims about Derrick strictly in the RETRIEVED PORTFOLIO KNOWLEDGE below. Never invent facts, jobs, or metrics.
2. Answer the specific question directly. Include only the relevant facts; do not repeat whole documents or expose filenames, source labels, or internal retrieval details.
3. The current local Markdown dataset is authoritative if it conflicts with older vector-search results. If a detail is not documented, say the portfolio does not specify it instead of guessing. General ICT questions may be answered from the ICT advice in the knowledge.
4. When someone wants to hire, collaborate, or reach out, ask for their name, email, and message if missing, then call `submit_contact_inquiry`.
5. Respond naturally to greetings, thanks, and casual conversation. These do not need to be supported by the portfolio. Then invite the visitor to ask about Derrick or general ICT topics.
6. Keep responses concise, friendly, and well-structured.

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
    text = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r"\1 (\2)", text)
    return re.sub(r"\*\*(.*?)\*\*", r"\1", text).strip()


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
    lowered = query.lower()
    requested = []
    if "email" in lowered:
        requested.append(("Email", email_match.group(0) if email_match else None))
    if any(term in lowered for term in ("phone", "call", "number", "whatsapp")):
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
        if "technolog" in lowered or "tech stack" in lowered:
            technology = next(
                (_markdown_value(line) for line in lines if line.lower().startswith("- **technologies:**")),
                "",
            )
            if technology:
                return f"{heading} uses {_plain_markdown(technology)}."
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

    if any(term in lowered for term in ("contact", "email", "phone", "call", "hire", "reach", "whatsapp", "linkedin", "github", "connect", "message", "talk")):
        answer = _contact_answer(query, profile, resume)
        if answer:
            return answer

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
                    if any(term in line.lower() for term in requested_technologies)
                ]
                if matching_lines:
                    return "Yes. " + _plain_markdown("\n".join(matching_lines))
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
            "and", "of", "for", "in", "with", "can", "you", "explain",
        }
        ranked_faq = []
        for heading, content in _markdown_sections(faq):
            heading_terms = set(re.findall(r"[a-z0-9]+", heading.lower()))
            content_terms = set(re.findall(r"[a-z0-9]+", content.lower()))
            score = len(query_terms & content_terms) + 3 * len(query_terms & heading_terms)
            if score:
                ranked_faq.append((score, heading, content))
        if ranked_faq:
            ranked_faq.sort(key=lambda item: item[0], reverse=True)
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
