# Agent Memory Configuration

Use this reference when default paths or credentials are not available.

## Defaults

- Memory directory: `AGENT_MEMORY_DIR`, then `SESSION_SYNC_MEMORY_DIR`, then the bundled fallback.
- Database directory: `<memory-dir>\.agent-memory`
- SQLite database: `<memory-dir>\.agent-memory\memory.sqlite`
- Temporary directory: `D:\Temp\agent-memory`
- Auth file: `%USERPROFILE%\.codex\auth.json`

## Memory Scopes

- `global`: Markdown files directly under `<memory-dir>`
- `work`: Markdown files under `<memory-dir>\work`
- `home`: Markdown files under `<memory-dir>\home`

Query scope can be selected by prefix:

```text
work: 客户 RAG 项目怎么定的？
home: Windows Terminal 当时怎么修的？
global: drawio mcp 改进计划
```

Without a prefix, queries search every scope.

## Environment Overrides

The CLI accepts explicit flags first, then environment variables, then defaults.

- `AGENT_MEMORY_DIR`: default memory directory
- `SESSION_SYNC_MEMORY_DIR`: fallback memory directory shared with the `session-sync` skill
- `AGENT_MEMORY_DB`: explicit SQLite database path
- `AGENT_MEMORY_AUTH`: auth JSON path
- `AGENT_MEMORY_TEMP`: temp directory
- `AGENT_MEMORY_EMBEDDING_API_KEY`: embedding API key
- `AGENT_MEMORY_RERANK_API_KEY`: rerank API key
- `AGENT_MEMORY_EMBEDDING_URL`: embedding endpoint
- `AGENT_MEMORY_RERANK_URL`: rerank endpoint
- `AGENT_MEMORY_EMBEDDING_MODEL`: embedding model
- `AGENT_MEMORY_RERANK_MODEL`: rerank model
- `AGENT_MEMORY_DAILY_INDEX_TIME`: daily index time in `HH:mm` form
- `AGENT_MEMORY_DAILY_BATCH_DELAY`: daily index delay between embedding batches

## Auth JSON

The default auth file is expected to contain:

```json
{
  "Embedding_API_KEY": "...",
  "Rerank_API_KEY": "..."
}
```

Environment variables override auth file values. This lets Claude Code, Hermes Agent, or CI wrappers provide credentials without reading Codex's auth file.

## Path Storage

The SQLite index stores Markdown source identity relative to the memory root:

```text
work/20260624-example.md
home/20260624-example.md
20260615-example.md
```

The CLI resolves those relative keys against the current `memory_dir` when printing query results or pruning missing files. This makes `.agent-memory` portable across machines where the synced `memory-session` root has a different absolute path.

## Cross-Agent Adapter

Give non-Codex agents this instruction:

```text
Before answering questions about prior sessions, project history, past decisions, restored context, or user preferences, run:
python %USERPROFILE%\.codex\skills\agent-memory\scripts\memory_cli.py query "<question>"
Use the returned Markdown as context and verify current files before editing.
```

## Daily Index Task

Install the Windows daily index task:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File %USERPROFILE%\.codex\skills\agent-memory\scripts\install-daily-index-task.ps1
```

Useful task commands:

```powershell
Get-ScheduledTask -TaskName AgentMemoryDailyIndex
Start-ScheduledTask -TaskName AgentMemoryDailyIndex
Unregister-ScheduledTask -TaskName AgentMemoryDailyIndex -Confirm:$false
```

Daily index log:

```text
D:\Temp\agent-memory\daily-index.log
```
