---
name: agent-memory
description: Semantic long-term memory retrieval, indexing, and local session distillation over Markdown session notes with BGE-M3 embeddings and bge-reranker-v2-m3 reranking. Use when the user asks to read historical memory, restore context, inspect prior sessions, recover previous decisions, query memory-session, use semantic memory, use long-term memory, or "use agent memory"; also use when the user asks for "语义记录更新", "记忆更新", "刷新语义记忆", "更新语义索引", "memory update", or to index/sync recent Markdown memory into semantic search; also use when the user asks for "本地语义提炼", "本地记忆提炼", "提炼本地会话", "把本地会话加入语义记忆", or to distill local .codex/sessions into semantic memory; also use before answering questions about prior project history, user preferences, or past agent decisions.
---

# Agent Memory

Use this skill to retrieve relevant long-term memory from local Markdown session notes before answering questions about prior work, decisions, user preferences, restored context, or project history.

The stable interface is the portable CLI in `scripts/memory_cli.py`. It is intentionally usable by Codex, Claude Code, Hermes Agent, and any terminal-capable agent.

## Default Paths

- Memory directory: `AGENT_MEMORY_DIR`, then `SESSION_SYNC_MEMORY_DIR`, then the bundled fallback.
- Database: `<memory-dir>\.agent-memory\memory.sqlite`
- Temp directory: `D:\Temp\agent-memory`
- Auth file: `%USERPROFILE%\.codex\auth.json`

Memory scopes are path-based:

- `global`: Markdown files directly under `memory-session`
- `work`: Markdown files under `memory-session\work`
- `home`: Markdown files under `memory-session\home`

Default queries search all scopes. A `work:` query searches only company/work memory. A `home:` query searches only personal/home/local memory.

The index stores Markdown source identity as a path relative to the memory root, such as `work/note.md`, `home/note.md`, or `note.md`. Query output resolves that key back to the current machine's `<memory-dir>` path. This keeps `.agent-memory` portable when `memory-session` is synced to a different absolute folder.

Read `references/config.md` only when a non-default path, environment variable override, or non-Codex agent setup is needed.

## Workflow

1. Run `status` before first use in a session.
2. Run `index` if the database is missing, stale, or has fewer indexed files than Markdown files.
3. Run `query` with the user's current question.
4. Use returned memory as context, not guaranteed truth. Verify current files or repo state before editing code.

When the user says `语义记录更新`, `记忆更新`, `刷新语义记忆`, `更新语义索引`, or asks to make newly synced Markdown memory searchable, run:

```powershell
python scripts\memory_cli.py index
```

Then report the indexed/updated/skipped file counts.

When the user says `本地语义提炼`, `本地记忆提炼`, `提炼本地会话`, or asks to put local Codex session history into semantic memory, run the two-step pipeline:

```text
.codex\sessions raw JSONL
        -> session-sync Markdown extraction
        -> memory-session Markdown
        -> agent-memory index
        -> semantic memory
```

For Codex on this machine, run:

```powershell
$shell = if (Get-Command pwsh -ErrorAction SilentlyContinue) { 'pwsh' } else { 'powershell' }
& $shell -NoProfile -ExecutionPolicy Bypass -File "$env:USERPROFILE\.codex\skills\session-sync\scripts\sync_session.ps1" -Destination "D:\Notes\文档-公司\Markdown文档\memory-session"
python scripts\memory_cli.py index
```

Then report the Markdown note path from `session-sync` and the index counts from `agent-memory`.

## Commands

Run from this skill directory:

```powershell
python scripts/memory_cli.py status
python scripts/memory_cli.py index
python scripts/memory_cli.py query "上次我们怎么设计 RAG 的 chunk 策略？" --top-k 8
python scripts/memory_cli.py query "work: 客户 RAG 项目怎么定的？" --top-k 8
python scripts/memory_cli.py query "home: Windows Terminal 当时怎么修的？" --top-k 8
python scripts/memory_cli.py query "semantic memory" --format json
python scripts/memory_cli.py rebuild
```

The query command embeds the query with `BAAI/bge-m3`, recalls local vectors by cosine similarity, reranks candidates with `bge-reranker-v2-m3`, and returns compact excerpts.

If rerank fails, the CLI falls back to vector-only results and marks the fallback in the output.

## Scheduled Indexing

Use the daily scheduled task when the user wants Markdown memory changes to enter semantic search without a resident watcher:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install-daily-index-task.ps1
```

The installer creates a per-user scheduled task named `AgentMemoryDailyIndex` that runs once per day at 18:00:

```powershell
python scripts\memory_cli.py index --quiet --batch-size 8 --batch-delay 1 --format json
```

Logs are written to `D:\Temp\agent-memory\daily-index.log`. Run `python scripts\memory_cli.py index` manually when immediate indexing is needed before 18:00.

## Output Expectations

Default output is Markdown for agent context:

```markdown
## Retrieved Memory

mode: reranked

### 1. note title
score: 0.9123
vector_score: 0.6231
source: C:\...\memory-session\work\note.md
source_key: work/note.md

Relevant excerpt...
```

Use `--format json` when another tool or agent wrapper needs structured data.

## Notes For Agents

- Do not expose API keys in responses.
- Do not edit Markdown memory files during query or indexing.
- Do not rely on Codex-only APIs; call the CLI.
- Keep returned excerpts compact in final answers unless the user asks for full recovered context.
- Prefer querying memory before guessing about past decisions.
