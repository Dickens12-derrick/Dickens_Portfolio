# Portfolio AI Assistant

The main Vite portfolio embeds a React chat widget from `../../src/components/PortfolioChatWidget.jsx`. This project also includes a standalone frontend in `frontend/`, served by the FastAPI backend. Both assistants use the same `/api/chat` endpoint and portfolio knowledge files. Keep the standalone profile, skills, and project details aligned with the main portfolio in `../../src/App.jsx`.

## Project structure

```text
repo/
├── AI Assistant/portfolio_ai_assistant/
│   ├── backend/
│   │   ├── app.py
│   │   ├── knowledge/
│   │   │   ├── resume.md
│   │   │   └── projects.md
│   │   ├── requirements.txt
│   │   └── .env.example
│   └── frontend/
│       ├── index.html
│       ├── styles.css
│       └── app.js
└── src/components/
    ├── PortfolioChatWidget.jsx
    └── PortfolioChatWidget.css
```

## Configure the backend

From `backend/`, create a `.env` file using `.env.example` as a reference. Configure Gemini with `GEMINI_API_KEY` or `GEMINI_API_KEY_2`, and optionally configure `OPENROUTER_API_KEY` as the fallback provider. `OWNER_NAME` and `OWNER_ROLE` are optional and default to Derrick's portfolio details. OpenAI is not used (`OPENAI_API_KEY` is ignored), so no OpenAI credits are needed.

Install dependencies and start the API:

```bash
cd "AI Assistant/portfolio_ai_assistant/backend"
python3 -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn app:app --reload --host 127.0.0.1 --port 8000
```

Confirm the API is reachable at `http://127.0.0.1:8000/api/health`. The API exposes `POST /api/chat`. Contact inquiries submitted through the assistant are appended to `inquiries.jsonl`, which is ignored by Git.

### How portfolio knowledge is used

The assistant uses retrieval-augmented generation; it does not fine-tune or retrain the language model. On each request, the backend loads the Markdown files from `backend/data/` and `backend/knowledge/`, selects the relevant sections, and passes them to the LLM as **system context** so the provider answers naturally and concisely (never dumping raw Markdown into the chat bubble). Supabase vector search is optional; the local Markdown files remain authoritative. Update those files to change the assistant's knowledge—no model retraining is needed. If both language-model providers fail, the backend logs the exact error to stdout (visible in Render Logs) and falls back to short, plain-text answers extracted from the Markdown.

The standalone frontend is served from the same API origin and uses that origin for API requests. If you host it separately, set the `assistant-api-url` meta tag in `frontend/index.html` to the backend's public base URL.

## Run the React portfolio

From the repository root, start the Vite development server:

```bash
npm install
npm run dev
```

The widget uses `VITE_AI_API_URL` as the API base URL when set. Otherwise it uses `http://127.0.0.1:8000` during local development and `https://dickens-portfolio.onrender.com` in production. For local development, set the variable in the repository-root `.env` file (see `.env.example`) and keep the backend running in a separate terminal. Restart Vite after changing it.

For deployments, you can override the production default by setting `VITE_AI_API_URL` in the frontend host's environment settings to the publicly reachable backend base URL, then rebuild/redeploy the frontend. Do not append `/api/chat` or `/api/health`; the widget adds the `/api/chat` route itself. A browser cannot reach a developer's `127.0.0.1`, so that fallback is used only during local development. Do not put backend API keys in Vite variables; values exposed to the client are public.

The backend allows the local Vite origins, `https://dickens-portfolio-chi.vercel.app`, and this portfolio's Vercel deployment/preview URLs by default. Values in `CORS_ORIGINS` are added to that allowlist, so a Render environment setting that contains only local origins will not block the deployed portfolio. In production, a `VITE_AI_API_URL` set to `localhost` or `127.0.0.1` is ignored in favor of the hosted API; visitors' devices cannot reach the developer's local server.

The backend tries **Gemini** first (`GEMINI_API_KEY` or `GEMINI_API_KEY_2`, default model `gemini-2.5-flash`), then **OpenRouter** using the fixed Free Models Router model `openrouter/free` at `https://openrouter.ai/api/v1/chat/completions`, and uses local Markdown answers from `backend/data/` if both providers fail or return an unusable reply. Vector search is disabled in the chat path. On Render's backend service, set one or both provider keys; the original setup also supports `OPENROUTER_API_KEY` as a secondary provider fallback. Other optional backend settings are `GEMINI_MODEL`, `OWNER_NAME`, `OWNER_ROLE`, and `CORS_ORIGINS`. Do not set the obsolete `OPENROUTER_MODEL` or `OPENROUTER_BASE_URL`; the Free Models Router endpoint and model are fixed by the backend. Provider failures are printed with `[GEMINI ERROR]` (or a one-time `[GEMINI WARNING]` for 403 permission denial), `[OpenRouter ERROR]`, and `[PORTFOLIO AI] FALLBACK TO LOCAL MARKDOWN` tags in Render Logs. The legacy `backend/setup_assistant.py` helper is disabled.
