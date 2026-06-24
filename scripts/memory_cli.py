"""Portable CLI for semantic long-term agent memory."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
from dataclasses import asdict, replace
from pathlib import Path

from edgefn_client import EdgeFNClient, EdgeFNError
from memory_store import (
    DEFAULT_MEMORY_DIR,
    DEFAULT_TEMP_DIR,
    connect,
    default_db_path,
    detect_scope,
    is_file_current,
    list_markdown_files,
    prune_deleted_files,
    resolve_memory_dir,
    search_vectors,
    sha256_file,
    split_markdown,
    source_full_path,
    source_key,
    status as store_status,
    upsert_file_chunks,
)


if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")


def env_path(name: str, default: Path) -> Path:
    value = os.environ.get(name)
    return Path(value) if value else default


def resolve_db(memory_dir: Path, db_path: str | None = None) -> Path:
    if db_path:
        return Path(db_path)
    if os.environ.get("AGENT_MEMORY_DB"):
        return Path(os.environ["AGENT_MEMORY_DB"])
    return default_db_path(memory_dir)


def resolve_cli_memory_dir(memory_dir: str | None = None) -> Path:
    configured = (
        memory_dir
        or os.environ.get("AGENT_MEMORY_DIR")
        or os.environ.get("SESSION_SYNC_MEMORY_DIR")
        or DEFAULT_MEMORY_DIR
    )
    return resolve_memory_dir(configured)


def compact_excerpt(text: str, max_chars: int = 1400) -> str:
    cleaned = "\n".join(line.rstrip() for line in text.strip().splitlines())
    if len(cleaned) <= max_chars:
        return cleaned
    return cleaned[: max_chars - 20].rstrip() + "\n...[truncated]"


def print_json(data: object) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


def command_status(args: argparse.Namespace) -> int:
    memory_dir = resolve_cli_memory_dir(args.memory_dir)
    db_path = resolve_db(memory_dir, args.db)
    markdown_files = list_markdown_files(memory_dir)
    if db_path.exists():
        conn = connect(db_path)
        data = store_status(conn, memory_dir)
        stale = 0
        for path in markdown_files:
            source_hash = sha256_file(path)
            source_mtime = path.stat().st_mtime
            if not is_file_current(conn, memory_dir, path, source_hash, source_mtime):
                stale += 1
        indexed_paths = {
            row[0] for row in conn.execute("SELECT source_path FROM files").fetchall()
        }
        markdown_paths = {source_key(memory_dir, path) for path in markdown_files}
        data["stale_files"] = stale
        data["orphaned_indexed_files"] = len(indexed_paths - markdown_paths)
    else:
        data = {
            "memory_dir": str(memory_dir),
            "markdown_files": len(markdown_files),
            "indexed_files": 0,
            "chunks": 0,
            "stale_files": len(markdown_files),
            "orphaned_indexed_files": 0,
        }
    data["db_path"] = str(db_path)
    data["db_exists"] = db_path.exists()
    data["temp_dir"] = str(env_path("AGENT_MEMORY_TEMP", DEFAULT_TEMP_DIR))
    if args.format == "json":
        print_json(data)
    else:
        print("## Agent Memory Status\n")
        for key, value in data.items():
            print(f"- {key}: {value}")
    return 0


def embed_batches(client: EdgeFNClient, texts: list[str], batch_size: int, batch_delay: float = 0.0) -> list[list[float]]:
    vectors: list[list[float]] = []
    for start in range(0, len(texts), batch_size):
        batch = texts[start : start + batch_size]
        vectors.extend(client.embed(batch))
        if batch_delay > 0 and start + batch_size < len(texts):
            time.sleep(batch_delay)
    return vectors


def command_index(args: argparse.Namespace) -> int:
    memory_dir = resolve_cli_memory_dir(args.memory_dir)
    db_path = resolve_db(memory_dir, args.db)
    temp_dir = env_path("AGENT_MEMORY_TEMP", DEFAULT_TEMP_DIR)
    temp_dir.mkdir(parents=True, exist_ok=True)

    conn = connect(db_path)
    client = EdgeFNClient(auth_path=args.auth)
    files = list_markdown_files(memory_dir)
    changed = 0
    skipped = 0
    chunks_written = 0

    for path in files:
        source_mtime = path.stat().st_mtime
        source_hash = sha256_file(path)
        source_path = source_key(memory_dir, path)
        if not args.force and is_file_current(conn, memory_dir, path, source_hash, source_mtime):
            skipped += 1
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        scope = detect_scope(memory_dir, path)
        chunks = split_markdown(text, path, source_hash, source_mtime, scope=scope, source_path=source_path)
        if not chunks:
            skipped += 1
            continue
        embeddings = embed_batches(client, [chunk.text for chunk in chunks], args.batch_size, args.batch_delay)
        upsert_file_chunks(conn, memory_dir, path, chunks, embeddings)
        changed += 1
        chunks_written += len(chunks)
        if not args.quiet:
            print(f"indexed: {path} ({len(chunks)} chunks)")

    removed = prune_deleted_files(conn, memory_dir)
    result = {
        "memory_dir": str(memory_dir),
        "db_path": str(db_path),
        "markdown_files": len(files),
        "indexed_or_updated_files": changed,
        "skipped_unchanged_files": skipped,
        "removed_missing_files": removed,
        "chunks_written": chunks_written,
    }
    if args.format == "json":
        print_json(result)
    else:
        print("\n## Agent Memory Index\n")
        for key, value in result.items():
            print(f"- {key}: {value}")
    return 0


def apply_rerank(client: EdgeFNClient, query: str, candidates, top_k: int):
    documents = [candidate.text for candidate in candidates]
    reranked = client.rerank(query, documents)
    output = []
    for item in reranked:
        index = int(item.get("index", -1))
        if 0 <= index < len(candidates):
            score = float(item.get("relevance_score", item.get("score", 0.0)))
            output.append(replace(candidates[index], score=score))
    output.sort(key=lambda item: (item.score if item.score is not None else item.vector_score), reverse=True)
    return output[:top_k]


def result_to_dict(result, memory_dir: Path) -> dict:
    data = asdict(result)
    data["score"] = result.score if result.score is not None else result.vector_score
    data["source_full_path"] = str(source_full_path(memory_dir, result.source_path))
    return data


def parse_scoped_query(query: str) -> tuple[str | None, str]:
    stripped = query.strip()
    prefixes = {
        "work:": "work",
        "work：": "work",
        "公司记忆:": "work",
        "公司记忆：": "work",
        "工作记忆:": "work",
        "工作记忆：": "work",
        "home:": "home",
        "home：": "home",
        "家庭记忆:": "home",
        "家庭记忆：": "home",
        "个人记忆:": "home",
        "个人记忆：": "home",
        "本机记忆:": "home",
        "本机记忆：": "home",
        "global:": "global",
        "global：": "global",
        "全局记忆:": "global",
        "全局记忆：": "global",
    }
    lowered = stripped.lower()
    for prefix, scope in prefixes.items():
        if lowered.startswith(prefix.lower()):
            return scope, stripped[len(prefix):].strip()
    return None, query


def command_query(args: argparse.Namespace) -> int:
    memory_dir = resolve_cli_memory_dir(args.memory_dir)
    db_path = resolve_db(memory_dir, args.db)
    if not db_path.exists():
        raise SystemExit(f"Index not found: {db_path}. Run `index` first.")

    conn = connect(db_path)
    client = EdgeFNClient(auth_path=args.auth)
    query_scope, query_text = parse_scoped_query(args.query)
    if args.scope != "auto":
        query_scope = None if args.scope == "all" else args.scope
    query_vector = client.embed(query_text)[0]
    candidates = search_vectors(conn, query_vector, limit=args.recall_k, scope=query_scope)
    mode = "vector-only"
    warning = None
    results = candidates[: args.top_k]

    if not args.no_rerank and candidates:
        try:
            results = apply_rerank(client, query_text, candidates, args.top_k)
            mode = "reranked"
        except EdgeFNError as exc:
            warning = f"Rerank failed; using vector-only results. {exc}"
            results = candidates[: args.top_k]

    payload = {
        "query": query_text,
        "scope": query_scope or "all",
        "mode": mode,
        "warning": warning,
        "db_path": str(db_path),
        "results": [result_to_dict(result, memory_dir) for result in results],
    }
    if args.format == "json":
        print_json(payload)
    else:
        print("## Retrieved Memory\n")
        print(f"mode: {mode}")
        print(f"scope: {query_scope or 'all'}")
        if warning:
            print(f"warning: {warning}")
        print("")
        if not results:
            print("No matching memory found.")
            return 0
        for index, result in enumerate(results, 1):
            score = result.score if result.score is not None else result.vector_score
            print(f"### {index}. {result.title}")
            print(f"score: {score:.6f}")
            print(f"vector_score: {result.vector_score:.6f}")
            print(f"source: {source_full_path(memory_dir, result.source_path)}")
            print(f"source_key: {result.source_path}")
            print(f"scope: {result.scope}")
            if result.heading_path:
                print(f"heading: {result.heading_path}")
            if result.session_id:
                print(f"session: {result.session_id}")
            print("")
            print(compact_excerpt(result.text, args.max_chars))
            print("")
    return 0


def command_rebuild(args: argparse.Namespace) -> int:
    memory_dir = resolve_cli_memory_dir(args.memory_dir)
    db_path = resolve_db(memory_dir, args.db)
    if db_path.exists():
        db_path.unlink()
    wal = Path(str(db_path) + "-wal")
    shm = Path(str(db_path) + "-shm")
    for sidecar in (wal, shm):
        if sidecar.exists():
            sidecar.unlink()
    if args.clear_temp:
        temp_dir = env_path("AGENT_MEMORY_TEMP", DEFAULT_TEMP_DIR)
        if temp_dir.exists():
            shutil.rmtree(temp_dir)
    args.force = True
    return command_index(args)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Semantic long-term memory CLI for agents.")
    parent = argparse.ArgumentParser(add_help=False)
    parent.add_argument("--memory-dir", help="Markdown memory directory.")
    parent.add_argument("--db", help="SQLite database path.")
    parent.add_argument("--auth", help="Auth JSON path.")
    parent.add_argument("--format", choices=["markdown", "json"], default="markdown")

    parser.add_argument("--memory-dir", help=argparse.SUPPRESS)
    parser.add_argument("--db", help=argparse.SUPPRESS)
    parser.add_argument("--auth", help=argparse.SUPPRESS)
    parser.add_argument("--format", choices=["markdown", "json"], default="markdown", help=argparse.SUPPRESS)

    subparsers = parser.add_subparsers(dest="command", required=True)

    status_parser = subparsers.add_parser("status", parents=[parent], help="Show index status.")
    status_parser.set_defaults(func=command_status)

    index_parser = subparsers.add_parser("index", parents=[parent], help="Index changed Markdown memory files.")
    index_parser.add_argument("--batch-size", type=int, default=16)
    index_parser.add_argument("--batch-delay", type=float, default=0.0)
    index_parser.add_argument("--force", action="store_true")
    index_parser.add_argument("--quiet", action="store_true")
    index_parser.set_defaults(func=command_index)

    query_parser = subparsers.add_parser("query", parents=[parent], help="Query indexed memory.")
    query_parser.add_argument("query")
    query_parser.add_argument("--top-k", type=int, default=8)
    query_parser.add_argument("--recall-k", type=int, default=40)
    query_parser.add_argument("--max-chars", type=int, default=1400)
    query_parser.add_argument("--no-rerank", action="store_true")
    query_parser.add_argument("--scope", choices=["auto", "all", "global", "work", "home"], default="auto")
    query_parser.set_defaults(func=command_query)

    rebuild_parser = subparsers.add_parser("rebuild", parents=[parent], help="Delete and rebuild the index.")
    rebuild_parser.add_argument("--batch-size", type=int, default=16)
    rebuild_parser.add_argument("--batch-delay", type=float, default=0.0)
    rebuild_parser.add_argument("--quiet", action="store_true")
    rebuild_parser.add_argument("--clear-temp", action="store_true")
    rebuild_parser.set_defaults(func=command_rebuild)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except EdgeFNError as exc:
        print(f"agent-memory error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
