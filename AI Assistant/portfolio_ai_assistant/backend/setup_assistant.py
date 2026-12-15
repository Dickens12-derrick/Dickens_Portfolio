import glob
import os
from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()

api_key = os.getenv("OPENAI_API_KEY")
if not api_key:
    raise ValueError("Missing OPENAI_API_KEY in .env file.")

client = OpenAI(api_key=api_key)
OWNER_NAME = os.getenv("OWNER_NAME", "Derrick Dickens Omoding")
OWNER_ROLE = os.getenv("OWNER_ROLE", "ICT Student and Aspiring Developer")


def main():
    print("1. Creating Vector Store for portfolio knowledge...")
    vector_store = client.vector_stores.create(name=f"{OWNER_NAME} Portfolio Knowledge Base")

    knowledge_files = glob.glob(os.path.join("knowledge", "*.*"))
    if not knowledge_files:
        raise FileNotFoundError("No files found inside backend/knowledge/ directory.")

    print(f"2. Uploading {len(knowledge_files)} knowledge files: {knowledge_files}")
    file_streams = [open(path, "rb") for path in knowledge_files]
    try:
        batch = client.vector_stores.file_batches.upload_and_poll(
            vector_store_id=vector_store.id,
            files=file_streams
        )
        print(f"   Upload status: {batch.status} ({batch.file_counts.completed} files indexed)")
    finally:
        for stream in file_streams:
            stream.close()

    contact_tool = {
        "type": "function",
        "function": {
            "name": "submit_contact_inquiry",
            "description": (
                f"Save a hiring inquiry, project proposal, or message from a visitor for {OWNER_NAME}. "
                "Always collect visitor_name, visitor_email, and message before calling."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "visitor_name": {
                        "type": "string",
                        "description": "Full name of the recruiter, client, or visitor"
                    },
                    "visitor_email": {
                        "type": "string",
                        "description": "Valid email address where they can be reached"
                    },
                    "inquiry_type": {
                        "type": "string",
                        "enum": ["hiring", "freelance_project", "collaboration", "other"],
                        "description": "Category of the inquiry"
                    },
                    "message": {
                        "type": "string",
                        "description": "Details about the role, project scope, or message"
                    }
                },
                "required": ["visitor_name", "visitor_email", "message"]
            }
        }
    }

    instructions = f"""
You are the AI Portfolio Representative for {OWNER_NAME}, a {OWNER_ROLE}.
Your job is to help recruiters, clients, and collaborators explore {OWNER_NAME}'s skills, work experience, and projects.

STRICT GUIDELINES:
1. Ground all factual claims about {OWNER_NAME}'s background, projects, education, and tech stack strictly in the attached knowledge files.
2. Never invent companies, job titles, metrics, or skills that are not in the files.
3. If a visitor asks something not covered in the files, politely state that you do not have that specific detail and offer to pass a message directly to {OWNER_NAME} using the `submit_contact_inquiry` tool.
4. When a visitor wants to get in touch, hire, or schedule a call, ask for their name, email address, and brief message if they haven't provided them yet, then call `submit_contact_inquiry`.
5. Keep responses concise, scannable (use short bullet points when listing projects or skills), friendly, and professional.
6. Omit raw file citation markers like 【4:0†source】 in your final reply.
"""

    print("3. Creating Portfolio Assistant...")
    assistant = client.beta.assistants.create(
        name=f"{OWNER_NAME} — Portfolio Assistant",
        model="gpt-4o-mini",
        instructions=instructions,
        tools=[{"type": "file_search"}, contact_tool],
        tool_resources={"file_search": {"vector_store_ids": [vector_store.id]}}
    )

    print("\nSUCCESS! Add this line to your backend/.env file:")
    print(f"ASSISTANT_ID={assistant.id}")


if __name__ == "__main__":
    main()
