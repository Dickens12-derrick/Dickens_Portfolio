"""Legacy OpenAI Assistants setup script (disabled).

The portfolio API no longer uses OpenAI or OPENAI_API_KEY: Gemini is the primary
provider and OpenRouter (free models) is the fallback. Portfolio knowledge lives
in backend/data and backend/knowledge and is passed to the LLM as system context
by app.py; see backend/.env.example for the supported environment variables.
"""


def main():
    print(
        "setup_assistant.py is disabled: OpenAI is not used by this project. "
        "Set GEMINI_API_KEY (or GEMINI_API_KEY_2) and optionally OPENROUTER_API_KEY, "
        "then start app.py with uvicorn."
    )


if __name__ == "__main__":
    main()
