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

From `backend/`, create a `.env` file using `.env.example` as a reference. Set `GEMINI_API_KEY`; `OWNER_NAME` and `OWNER_ROLE` are optional and default to Derrick's portfolio details.

Install dependencies and start the API:

```bash
cd "AI Assistant/portfolio_ai_assistant/backend"
python3 -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate
pip install -r requirements.txt
uvicorn app:app --reload --host 127.0.0.1 --port 8000
```

Confirm the API is reachable at `http://127.0.0.1:8000/api/health`. The API exposes `POST /api/chat`. Contact inquiries submitted through the assistant are appended to `inquiries.jsonl`, which is ignored by Git.

### How portfolio knowledge is used

The assistant uses retrieval-augmented generation; it does not fine-tune or retrain the language model. On each request, the backend loads the Markdown files from `backend/data/` and `backend/knowledge/`, retrieves relevant context, and asks the configured provider to answer only the visitor's question. Supabase vector search is optional; the local Markdown files remain the fallback. Update those files to change the assistant's knowledge—no model retraining is needed. If both language-model providers are unavailable, the backend answers common portfolio questions directly from the Markdown and still responds naturally to greetings and thanks.

The standalone frontend is served from the same API origin and uses that origin for API requests. If you host it separately, set the `assistant-api-url` meta tag in `frontend/index.html` to the backend's public base URL.

## Run the React portfolio

From the repository root, start the Vite development server:

```bash
npm install
npm run dev
```

The widget uses `VITE_AI_API_URL` as the API base URL; its local default is `http://127.0.0.1:8000`. For local development, set it in the repository-root `.env` file (see `.env.example`) and keep the backend running in a separate terminal. Restart Vite after changing it.

For deployments, set `VITE_AI_API_URL` in the frontend host's environment settings to the publicly reachable backend base URL (for this site, `https://dickens-portfolio.onrender.com`), then rebuild/redeploy the frontend. Do not append `/api/chat` or `/api/health`; the widget adds the `/api/chat` route itself. A browser cannot reach a developer's `127.0.0.1`, so the widget only uses that fallback during local development. Do not put backend API keys in Vite variables; values exposed to the client are public.

The backend allows the local Vite origins and `https://dickens-portfolio-chi.vercel.app` by default. Values in `CORS_ORIGINS` are added to that allowlist, so a Render environment setting that contains only local origins will not block the deployed portfolio.

Set `OPENROUTER_API_KEY`, optionally `OPENROUTER_BASE_URL` and `OPENROUTER_MODEL`, in the backend host environment to use OpenRouter. The backend tries OpenRouter first, then Gemini, then the local Markdown fallback. The legacy `backend/setup_assistant.py` helper is not used by the FastAPI API.
