import argparse
import os
import re
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

load_dotenv()

MODEL_NAME = "BAAI/bge-small-en-v1.5"  # 384 dimensions
EMBEDDING_DIMENSIONS = 384
DATA_DIR = Path(__file__).parent / "data"
TABLE_NAME = "portfolio_documents"

HEADING_SPLIT_RE = re.compile(r"(?m)^(?=##\s+)")

SOURCE_ALIASES = {
    "ict_faq_and_advice_2.md": "ict_faq_and_advice.md",
}

SOURCE_CATEGORIES = {
    "ict_faq_and_advice.md": "general_ict",
    "profile.md": "portfolio_profile",
    "projects.md": "portfolio_projects",
    "resume.md": "portfolio_resume",
}


def normalize_source_name(filename: str) -> str:
    """Normalize legacy/duplicate knowledge base filenames."""
    base_name = Path(filename).name
    return SOURCE_ALIASES.get(base_name, base_name)


def get_source_category(source_name: str) -> str:
    """Map a normalized knowledge base filename to its retrieval category."""
    normalized = normalize_source_name(source_name)
    return SOURCE_CATEGORIES.get(normalized, "general")


def chunk_markdown_by_heading(text: str, source_name: str) -> list[dict]:
    """Split a Markdown document cleanly on `## ` headings with rich metadata."""
    normalized_source = normalize_source_name(source_name)
    category = get_source_category(normalized_source)
    stripped = text.strip()
    if not stripped:
        return []

    raw_parts = HEADING_SPLIT_RE.split(stripped)
    chunks: list[dict] = []

    for part in raw_parts:
        block = part.strip()
        if not block:
            continue

        lines = block.splitlines()
        first_line = lines[0].strip()

        if first_line.startswith("## "):
            section = re.sub(r"^#+\s*", "", first_line).strip()
            body = "\n".join(lines[1:]).strip()
            content = f"{section}\n{body}".strip() if body else section
        else:
            # Preamble before the first `## ` heading: strip top-level `# Title` lines
            # and skip title-only headers so no empty chunks are inserted.
            body_lines = [line for line in lines if not re.match(r"^\s*#\s+", line)]
            body = "\n".join(body_lines).strip()
            if not body:
                continue
            section = "Introduction"
            content = body

        if not content:
            continue

        chunks.append(
            {
                "source": normalized_source,
                "content": content,
                "metadata": {
                    "source": normalized_source,
                    "section": section,
                    "category": category,
                    "chunk_index": len(chunks),
                },
            }
        )

    return chunks


def load_knowledge_chunks(data_dir: Path = DATA_DIR) -> list[dict]:
    """Load and heading-chunk all Markdown files in data_dir, deduplicating aliases."""
    if not data_dir.exists():
        return []

    # Sort canonical names before alias filenames (e.g. ict_faq_and_advice.md before _2.md).
    md_files = sorted(
        data_dir.rglob("*.md"),
        key=lambda path: (path.name in SOURCE_ALIASES, path.name.lower()),
    )

    all_chunks: list[dict] = []
    seen_keys: set[tuple[str, str, str]] = set()
    chunk_counts_by_source: dict[str, int] = {}

    for file_path in md_files:
        raw_text = file_path.read_text(encoding="utf-8")
        normalized_source = normalize_source_name(file_path.name)
        file_chunks = chunk_markdown_by_heading(raw_text, normalized_source)

        for chunk in file_chunks:
            dedup_key = (
                chunk["source"],
                chunk["metadata"]["section"].lower(),
                chunk["content"],
            )
            if dedup_key in seen_keys:
                continue
            seen_keys.add(dedup_key)

            idx = chunk_counts_by_source.get(normalized_source, 0)
            chunk["metadata"]["chunk_index"] = idx
            chunk_counts_by_source[normalized_source] = idx + 1
            all_chunks.append(chunk)

    return all_chunks


def _create_supabase_client():
    from supabase import create_client

    supabase_url = os.environ.get("SUPABASE_URL", "").strip()
    supabase_key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "").strip()
    if not supabase_url or not supabase_key:
        raise RuntimeError(
            "SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY must be set in the backend environment."
        )
    return create_client(supabase_url, supabase_key)


def embed_texts(texts: list[str], embed_model=None) -> list[list[float]]:
    """Generate normalized embeddings and verify vector dimension compatibility."""
    if not texts:
        return []
    if embed_model is None:
        from fastembed import TextEmbedding

        embed_model = TextEmbedding(model_name=MODEL_NAME)

    vectors: list[list[float]] = []
    for raw_vec in embed_model.embed(texts):
        vec = [float(x) for x in raw_vec.tolist()] if hasattr(raw_vec, "tolist") else [float(x) for x in raw_vec]
        if len(vec) != EMBEDDING_DIMENSIONS:
            raise ValueError(
                f"Embedding dimension mismatch for {MODEL_NAME}: "
                f"expected {EMBEDDING_DIMENSIONS}, got {len(vec)}."
            )
        vectors.append(vec)
    return vectors


def clear_documents(supabase_client) -> None:
    """Remove all existing rows from portfolio_documents before clean re-ingestion."""
    supabase_client.table(TABLE_NAME).delete().neq("id", 0).execute()
    print(f"Cleared existing rows from '{TABLE_NAME}'.", flush=True)


def ingest(
    clear_existing: bool = True,
    dry_run: bool = False,
    data_dir: Path = DATA_DIR,
    batch_size: int = 50,
    supabase_client=None,
    embed_model=None,
) -> list[dict]:
    """Chunk knowledge Markdown files by heading, embed them, and insert into Supabase."""
    chunks = load_knowledge_chunks(data_dir=data_dir)
    if not chunks:
        print(f"No Markdown chunks found in {data_dir}.", flush=True)
        return []

    print(
        f"Prepared {len(chunks)} heading-based chunks from {data_dir} "
        f"(model={MODEL_NAME}, dims={EMBEDDING_DIMENSIONS}).",
        flush=True,
    )

    if dry_run:
        for chunk in chunks:
            meta = chunk["metadata"]
            print(
                f"  - [{meta['category']}] {meta['source']} :: {meta['section']} "
                f"({len(chunk['content'])} chars)",
                flush=True,
            )
        return chunks

    client = supabase_client or _create_supabase_client()
    embeddings = embed_texts([chunk["content"] for chunk in chunks], embed_model=embed_model)

    records = [
        {
            "source": chunk["source"],
            "content": chunk["content"],
            "metadata": chunk["metadata"],
            "embedding": embedding,
        }
        for chunk, embedding in zip(chunks, embeddings)
    ]

    if clear_existing:
        clear_documents(client)

    for start in range(0, len(records), batch_size):
        batch = records[start : start + batch_size]
        client.table(TABLE_NAME).insert(batch).execute()

    print(f"Inserted {len(records)} clean chunks into '{TABLE_NAME}'.", flush=True)
    return records


def main(argv: Optional[list[str]] = None) -> None:
    parser = argparse.ArgumentParser(
        description="Heading-chunk portfolio Markdown files and ingest into Supabase pgvector."
    )
    parser.add_argument(
        "--clear",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Clear existing rows from portfolio_documents before inserting (default: True; pass --no-clear to append).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview heading-based chunks and metadata without connecting to Supabase.",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=DATA_DIR,
        help="Directory containing knowledge base Markdown files.",
    )
    args = parser.parse_args(argv)

    ingest(
        clear_existing=args.clear,
        dry_run=args.dry_run,
        data_dir=args.data_dir,
    )


if __name__ == "__main__":
    main()
