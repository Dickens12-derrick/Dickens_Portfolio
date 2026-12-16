import os
from pathlib import Path
from dotenv import load_dotenv
from fastembed import TextEmbedding
from supabase import create_client

load_dotenv()

SUPABASE_URL = os.environ["SUPABASE_URL"]
SUPABASE_KEY = os.environ["SUPABASE_SERVICE_ROLE_KEY"]
MODEL_NAME = "BAAI/bge-small-en-v1.5"  # 384 dimensions
DATA_DIR = Path(__file__).parent / "data"

supabase = create_client(SUPABASE_URL, SUPABASE_KEY)
embed_model = TextEmbedding(model_name=MODEL_NAME)

def chunk_text(text: str, chunk_size: int = 800, overlap: int = 150) -> list[str]:
    chunks = []
    start = 0
    while start < len(text):
        end = start + chunk_size
        chunks.append(text[start:end].strip())
        start += chunk_size - overlap
    return [c for c in chunks if c]

def ingest():
    supabase.table("portfolio_documents").delete().neq("id", 0).execute()

    items = []
    for file_path in DATA_DIR.rglob("*"):
        if file_path.suffix.lower() not in {".md", ".txt", ".json"}:
            continue
        raw_text = file_path.read_text(encoding="utf-8")
        for idx, chunk in enumerate(chunk_text(raw_text)):
            items.append((file_path, idx, chunk))

    if not items:
        print(f"No .md, .txt, or .json files found in {DATA_DIR}")
        return

    embeddings = list(embed_model.embed([item[2] for item in items]))
    records = [
        {
            "source": file_path.name,
            "content": chunk,
            "metadata": {"chunk_index": idx, "path": str(file_path.relative_to(DATA_DIR))},
            "embedding": emb.tolist(),
        }
        for (file_path, idx, chunk), emb in zip(items, embeddings)
    ]

    supabase.table("portfolio_documents").insert(records).execute()
    print(f"Inserted {len(records)} chunks into Supabase.")

if __name__ == "__main__":
    ingest()
