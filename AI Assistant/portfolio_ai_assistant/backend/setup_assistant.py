"""Legacy OpenAI Assistants setup script (disabled).

The portfolio API no longer uses OpenAI or OPENAI_API_KEY: OpenRouter's free
models router is the primary provider and Gemini is an optional fallback.
Portfolio knowledge lives in backend/data and backend/knowledge and is passed
to the LLM as system context by app.py; see backend/.env.example for the
supported environment variables.
"""


def main():
    print(
        "setup_assistant.py is disabled: OpenAI is not used by this project. "
        "Set OPENROUTER_API_KEY and optionally GEMINI_API_KEY (or GEMINI_API_KEY_2), "
        "then start app.py with uvicorn."
    )


if __name__ == "__main__":
    main()
