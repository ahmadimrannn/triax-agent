from pathlib import Path


# KB folder path.
KB_DIR = Path(__file__).resolve().parents[1] / "kb"


# List KB doc ids and paths.
def list_kb_docs() -> list[tuple[str, Path]]:
    # Collect txt docs that are not absent-topics files.
    docs = []
    # Loop sorted files.
    for path in sorted(KB_DIR.glob("*.txt")):
        # Skip helper files starting with underscore.
        if path.name.startswith("_"):
            # Next file.
            continue
        # Add doc id and path.
        docs.append((path.stem, path))
    # Return docs.
    return docs


# Read one KB doc text.
def read_kb_doc(doc_id: str) -> str:
    # Build path.
    path = KB_DIR / f"{doc_id}.txt"
    # Read text.
    return path.read_text(encoding="utf-8")


# Read all KB doc texts by id.
def load_kb_texts() -> dict[str, str]:
    # Build map.
    return {doc_id: path.read_text(encoding="utf-8") for doc_id, path in list_kb_docs()}


# Count KB chunks without making embeddings.
def count_kb_chunks() -> tuple[int, int]:
    # Import chunker lazily.
    from utils.chunk_text import chunk_text
    # Count docs.
    doc_count = 0
    # Count chunks.
    chunk_count = 0
    # Loop docs.
    for _, path in list_kb_docs():
        # Increment docs.
        doc_count += 1
        # Chunk text.
        chunks = chunk_text(path.read_text(encoding="utf-8"))
        # Add chunk count.
        chunk_count += len(chunks)
    # Return counts.
    return doc_count, chunk_count


# Read absent topics list.
def read_absent_topics() -> list[str]:
    # Read file.
    path = KB_DIR / "_absent_topics.txt"
    # Collect topic lines.
    topics = []
    # Loop lines.
    for line in path.read_text(encoding="utf-8").splitlines():
        # Strip whitespace.
        clean = line.strip()
        # Keep markdown bullets only.
        if clean.startswith("- "):
            # Add topic.
            topics.append(clean[2:].strip())
    # Return topics.
    return topics
