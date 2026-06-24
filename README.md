# Agent Memory Skill

Language: English | [中文](README.zh-CN.md)

`agent-memory` is a portable Codex skill for semantic long-term memory over local Markdown session notes. It indexes memory notes with `BAAI/bge-m3`, retrieves candidates by local cosine similarity, reranks them with `bge-reranker-v2-m3`, and returns compact Markdown context for agents.

The skill is designed to work from any terminal-capable agent, including Codex, Claude Code, and Hermes Agent.

## Features

- Index Markdown memory notes into a local SQLite database.
- Use `BAAI/bge-m3` dense embeddings through an EdgeFN-compatible API.
- Rerank retrieved candidates with `bge-reranker-v2-m3`.
- Query all memory by default, or restrict by scope with `work:`, `home:`, or `global:`.
- Keep durable memory as readable Markdown and use SQLite only as the semantic index.
- Run an optional Windows daily scheduled index task at 18:00.

## Layout

```text
agent-memory/
├── SKILL.md
├── agents/
│   └── openai.yaml
├── references/
│   └── config.md
└── scripts/
    ├── edgefn_client.py
    ├── install-daily-index-task.ps1
    ├── memory_cli.py
    └── memory_store.py
```

The memory root is resolved in this order:

```text
--memory-dir argument
AGENT_MEMORY_DIR
SESSION_SYNC_MEMORY_DIR
bundled fallback
```

Memory scopes are path-based:

```text
memory-session\
  *.md        -> global
  work\*.md  -> work
  home\*.md  -> home
```

The SQLite index stores source identity relative to the memory root, for example `work/note.md` or `home/note.md`. Query output resolves that key back to the current machine's absolute memory path, so a synced `.agent-memory` directory remains portable across different local folders.

## Install

Copy or clone this folder into your Codex skills directory:

```powershell
$dest = "$env:USERPROFILE\.codex\skills\agent-memory"
git clone git@github.com:CycSpring/Agent-memory-skill.git $dest
```

Restart Codex Desktop after installing or updating the skill so it reloads skill metadata.

## Credentials

By default, the CLI reads:

```text
%USERPROFILE%\.codex\auth.json
```

Expected keys:

```json
{
  "Embedding_API_KEY": "...",
  "Rerank_API_KEY": "..."
}
```

Environment variables can override the auth file:

```powershell
$env:AGENT_MEMORY_EMBEDDING_API_KEY = "..."
$env:AGENT_MEMORY_RERANK_API_KEY = "..."
```

Do not commit credentials, SQLite indexes, or generated logs.

## Usage

Run from the skill folder:

```powershell
python scripts\memory_cli.py status
python scripts\memory_cli.py index
python scripts\memory_cli.py query "之前怎么设计 memory skill？" --top-k 8
python scripts\memory_cli.py query "work: 客户 RAG 项目怎么定的？" --top-k 8
python scripts\memory_cli.py query "home: Windows Terminal 当时怎么修的？" --top-k 8
```

JSON output is available for wrappers:

```powershell
python scripts\memory_cli.py query "semantic memory" --format json
```

## Daily Index Task

Install a Windows scheduled task that updates the semantic index every day at 18:00:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install-daily-index-task.ps1 -MemoryDir "D:\Notes\文档-公司\Markdown文档\memory-session"
```

If `AGENT_MEMORY_DIR` or `SESSION_SYNC_MEMORY_DIR` is already set, `-MemoryDir` can be omitted:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install-daily-index-task.ps1
```

Useful task commands:

```powershell
Get-ScheduledTask -TaskName AgentMemoryDailyIndex
Start-ScheduledTask -TaskName AgentMemoryDailyIndex
Unregister-ScheduledTask -TaskName AgentMemoryDailyIndex -Confirm:$false
```

Log file:

```text
D:\Temp\agent-memory\daily-index.log
```

## Session Sync Pipeline

This skill is intended to work after a separate session-sync step:

```text
.codex\sessions raw JSONL
        -> session-sync Markdown extraction
        -> memory-session Markdown
        -> agent-memory index
        -> semantic memory
```

Do not index raw `.codex\sessions` JSONL directly unless you intentionally want noisy low-level tool logs in retrieval.

## Validation

Basic local checks:

```powershell
python -m py_compile scripts\edgefn_client.py scripts\memory_cli.py scripts\memory_store.py
python %USERPROFILE%\.codex\skills\.system\skill-creator\scripts\quick_validate.py .
```
## 致谢
欢迎提 Issue 或直接发 PR，感谢 [Linux.do](https://linux.do) 社区推动。
