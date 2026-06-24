"""SQLite-backed memory index for Markdown session notes."""

from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable


DEFAULT_MEMORY_DIR = Path(r"D:\Notes\文档-公司\Markdown文档\memory-session")
DEFAULT_TEMP_DIR = Path(r"D:\Temp\agent-memory")
INDEX_DIR_NAME = ".agent-memory"
DB_NAME = "memory.sqlite"


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    source_path: str
    scope: str
    source_mtime: float
    source_hash: str
    title: str
    session_id: str
    heading_path: str
    chunk_index: int
    text: str


@dataclass(frozen=True)
class SearchResult:
    chunk_id: str
    source_path: str
    scope: str
    title: str
    session_id: str
    heading_path: str
    chunk_index: int
    text: str
    vector_score: float
    score: float | None = None


def resolve_memory_dir(memory_dir: str | Path | None = None) -> Path:
    return Path(memory_dir or DEFAULT_MEMORY_DIR).expanduser()


def default_db_path(memory_dir: str | Path | None = None) -> Path:
    return resolve_memory_dir(memory_dir) / INDEX_DIR_NAME / DB_NAME


def source_key(memory_dir: str | Path, path: Path) -> str:
    root = resolve_memory_dir(memory_dir).resolve()
    resolved = path.resolve()
    try:
        return resolved.relative_to(root).as_posix()
    except ValueError:
        return str(resolved)


def source_full_path(memory_dir: str | Path, source_path: str) -> Path:
    path = Path(source_path)
    if path.is_absolute():
        return path
    return resolve_memory_dir(memory_dir) / Path(*source_path.split("/"))


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def connect(db_path: str | Path) -> sqlite3.Connection:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    init_db(conn)
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS files (
            source_path TEXT PRIMARY KEY,
            source_mtime REAL NOT NULL,
            source_hash TEXT NOT NULL,
            indexed_at REAL NOT NULL,
            chunk_count INTEGER NOT NULL
        );

        CREATE TABLE IF NOT EXISTS chunks (
            chunk_id TEXT PRIMARY KEY,
            source_path TEXT NOT NULL,
            scope TEXT NOT NULL DEFAULT 'global',
            source_mtime REAL NOT NULL,
            source_hash TEXT NOT NULL,
            title TEXT NOT NULL,
            session_id TEXT NOT NULL,
            heading_path TEXT NOT NULL,
            chunk_index INTEGER NOT NULL,
            text TEXT NOT NULL,
            embedding_json TEXT NOT NULL,
            created_at REAL NOT NULL,
            FOREIGN KEY(source_path) REFERENCES files(source_path) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_chunks_source_path ON chunks(source_path);
        CREATE INDEX IF NOT EXISTS idx_chunks_session_id ON chunks(session_id);
        CREATE INDEX IF NOT EXISTS idx_chunks_scope ON chunks(scope);
        """
    )
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(chunks)").fetchall()}
    if "scope" not in columns:
        conn.execute("ALTER TABLE chunks ADD COLUMN scope TEXT NOT NULL DEFAULT 'global'")
    conn.commit()


def list_markdown_files(memory_dir: str | Path) -> list[Path]:
    root = resolve_memory_dir(memory_dir)
    if not root.exists():
        return []
    files: list[Path] = []
    for path in root.rglob("*.md"):
        parts = set(path.relative_to(root).parts)
        if INDEX_DIR_NAME in parts:
            continue
        files.append(path)
    return sorted(files)


def detect_scope(memory_dir: str | Path, path: Path) -> str:
    root = resolve_memory_dir(memory_dir)
    try:
        relative = path.relative_to(root)
    except ValueError:
        return "global"
    first = relative.parts[0].lower() if relative.parts else ""
    if first in {"work", "home"}:
        return first
    return "global"


def file_record(conn: sqlite3.Connection, memory_dir: str | Path, path: Path) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM files WHERE source_path = ?", (source_key(memory_dir, path),)).fetchone()


def is_file_current(
    conn: sqlite3.Connection,
    memory_dir: str | Path,
    path: Path,
    source_hash: str,
    source_mtime: float,
) -> bool:
    row = file_record(conn, memory_dir, path)
    if row is None:
        return False
    return row["source_hash"] == source_hash and abs(float(row["source_mtime"]) - source_mtime) < 0.001


def remove_file(conn: sqlite3.Connection, source: str) -> None:
    conn.execute("DELETE FROM chunks WHERE source_path = ?", (source,))
    conn.execute("DELETE FROM files WHERE source_path = ?", (source,))


def upsert_file_chunks(
    conn: sqlite3.Connection,
    memory_dir: str | Path,
    path: Path,
    chunks: list[Chunk],
    embeddings: list[list[float]],
) -> None:
    if len(chunks) != len(embeddings):
        raise ValueError("chunks and embeddings length mismatch")
    if not chunks:
        return
    source = source_key(memory_dir, path)
    remove_file(conn, source)
    now = time.time()
    first = chunks[0]
    conn.execute(
        """
        INSERT INTO files (source_path, source_mtime, source_hash, indexed_at, chunk_count)
        VALUES (?, ?, ?, ?, ?)
        """,
        (source, first.source_mtime, first.source_hash, now, len(chunks)),
    )
    conn.executemany(
        """
        INSERT INTO chunks (
            chunk_id, source_path, scope, source_mtime, source_hash, title, session_id,
            heading_path, chunk_index, text, embedding_json, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                chunk.chunk_id,
                chunk.source_path,
                chunk.scope,
                chunk.source_mtime,
                chunk.source_hash,
                chunk.title,
                chunk.session_id,
                chunk.heading_path,
                chunk.chunk_index,
                chunk.text,
                json.dumps(embedding, separators=(",", ":")),
                now,
            )
            for chunk, embedding in zip(chunks, embeddings)
        ],
    )
    conn.commit()


def status(conn: sqlite3.Connection, memory_dir: str | Path) -> dict[str, int | str]:
    markdown_count = len(list_markdown_files(memory_dir))
    file_count = conn.execute("SELECT COUNT(*) FROM files").fetchone()[0]
    chunk_count = conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
    scope_counts = {
        row["scope"]: int(row["count"])
        for row in conn.execute("SELECT scope, COUNT(*) AS count FROM chunks GROUP BY scope").fetchall()
    }
    return {
        "memory_dir": str(resolve_memory_dir(memory_dir)),
        "markdown_files": markdown_count,
        "indexed_files": int(file_count),
        "chunks": int(chunk_count),
        "scope_counts": json.dumps(scope_counts, ensure_ascii=False, separators=(",", ":")),
    }


def detect_title(text: str, path: Path) -> str:
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("# "):
            return stripped[2:].strip() or path.stem
    return path.stem


def detect_session_id(path: Path, text: str) -> str:
    match = re.search(r"\b(20\d{6}-\d{6}(?:-[0-9a-fA-F-]+)?)\b", path.stem)
    if match:
        return match.group(1)
    match = re.search(r"session(?:\s+id)?\s*[:：]\s*([0-9a-fA-F-]{12,})", text, re.IGNORECASE)
    if match:
        return match.group(1)
    return path.stem


def estimate_tokens(text: str) -> int:
    ascii_words = re.findall(r"[A-Za-z0-9_]+", text)
    cjk_chars = re.findall(r"[\u3400-\u9fff]", text)
    other_chars = max(len(text) - sum(len(word) for word in ascii_words) - len(cjk_chars), 0)
    return len(ascii_words) + len(cjk_chars) + other_chars // 4


def split_markdown(
    text: str,
    path: Path,
    source_hash: str,
    source_mtime: float,
    scope: str = "global",
    source_path: str | None = None,
) -> list[Chunk]:
    title = detect_title(text, path)
    session_id = detect_session_id(path, text)
    source = source_path or str(path)
    heading_stack: list[tuple[int, str]] = []
    sections: list[tuple[str, str]] = []
    current_heading = title
    current_lines: list[str] = []

    def flush() -> None:
        nonlocal current_lines
        body = "\n".join(current_lines).strip()
        if body:
            sections.append((current_heading, body))
        current_lines = []

    for line in text.splitlines():
        heading = re.match(r"^(#{1,6})\s+(.+?)\s*$", line)
        if heading:
            flush()
            level = len(heading.group(1))
            label = heading.group(2).strip()
            heading_stack[:] = [(lvl, name) for lvl, name in heading_stack if lvl < level]
            heading_stack.append((level, label))
            current_heading = " > ".join(name for _, name in heading_stack)
        current_lines.append(line)
    flush()

    chunks: list[Chunk] = []
    chunk_index = 0
    min_tokens = 500
    max_tokens = 900
    overlap_lines = 4

    for heading_path, body in sections or [(title, text)]:
        paragraphs = re.split(r"\n\s*\n", body)
        buffer: list[str] = []
        buffer_tokens = 0
        previous_tail: list[str] = []

        def emit() -> None:
            nonlocal buffer, buffer_tokens, chunk_index, previous_tail
            chunk_text = "\n\n".join(part for part in buffer if part.strip()).strip()
            if not chunk_text:
                buffer = []
                buffer_tokens = 0
                return
            chunk_hash = sha256_text(f"{source}|{source_hash}|{chunk_index}|{chunk_text}")
            chunks.append(
                Chunk(
                    chunk_id=chunk_hash,
                    source_path=source,
                    scope=scope,
                    source_mtime=source_mtime,
                    source_hash=source_hash,
                    title=title,
                    session_id=session_id,
                    heading_path=heading_path,
                    chunk_index=chunk_index,
                    text=chunk_text,
                )
            )
            chunk_index += 1
            lines = chunk_text.splitlines()
            previous_tail = lines[-overlap_lines:] if len(lines) > overlap_lines else lines
            buffer = ["\n".join(previous_tail)] if previous_tail else []
            buffer_tokens = estimate_tokens(buffer[0]) if buffer else 0

        for paragraph in paragraphs:
            paragraph = paragraph.strip()
            if not paragraph:
                continue
            tokens = estimate_tokens(paragraph)
            if buffer and buffer_tokens + tokens > max_tokens and buffer_tokens >= min_tokens:
                emit()
            buffer.append(paragraph)
            buffer_tokens += tokens
            if buffer_tokens >= max_tokens:
                emit()
        if buffer:
            emit()

    return chunks


def load_chunks(conn: sqlite3.Connection) -> Iterable[tuple[sqlite3.Row, list[float]]]:
    rows = conn.execute("SELECT * FROM chunks").fetchall()
    for row in rows:
        yield row, json.loads(row["embedding_json"])


def cosine_similarity(a: list[float], b: list[float]) -> float:
    dot = 0.0
    norm_a = 0.0
    norm_b = 0.0
    for av, bv in zip(a, b):
        dot += av * bv
        norm_a += av * av
        norm_b += bv * bv
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (math.sqrt(norm_a) * math.sqrt(norm_b))


def search_vectors(
    conn: sqlite3.Connection,
    query_vector: list[float],
    limit: int = 40,
    scope: str | None = None,
) -> list[SearchResult]:
    results: list[SearchResult] = []
    for row, vector in load_chunks(conn):
        row_scope = row["scope"] if "scope" in row.keys() else "global"
        if scope and row_scope != scope:
            continue
        score = cosine_similarity(query_vector, vector)
        results.append(
            SearchResult(
                chunk_id=row["chunk_id"],
                source_path=row["source_path"],
                scope=row_scope,
                title=row["title"],
                session_id=row["session_id"],
                heading_path=row["heading_path"],
                chunk_index=int(row["chunk_index"]),
                text=row["text"],
                vector_score=score,
            )
        )
    results.sort(key=lambda item: item.vector_score, reverse=True)
    return results[:limit]


def prune_deleted_files(conn: sqlite3.Connection, memory_dir: str | Path) -> int:
    rows = conn.execute("SELECT source_path FROM files").fetchall()
    removed = 0
    for row in rows:
        path = source_full_path(memory_dir, row["source_path"])
        if not path.exists():
            remove_file(conn, row["source_path"])
            removed += 1
    if removed:
        conn.commit()
    return removed
