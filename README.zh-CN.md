# Agent Memory Skill

语言：[English](README.md) | 中文

`agent-memory` 是一个面向 Codex 的长期语义记忆 skill。它把本地 Markdown 会话记忆切块后，用 `BAAI/bge-m3` 生成 embedding，存入本地 SQLite 索引；查询时先做本地向量召回，再用 `bge-reranker-v2-m3` 精排，最后返回适合智能体阅读的精简 Markdown 上下文。

这个 skill 的核心接口是命令行脚本，所以不只 Codex 能用，Claude Code、Hermes Agent 等能调用终端命令的智能体也可以复用。

## 功能

- 将 Markdown 记忆笔记索引到本地 SQLite 数据库。
- 通过 EdgeFN 兼容 API 调用 `BAAI/bge-m3` 生成 dense embedding。
- 使用 `bge-reranker-v2-m3` 对召回结果做二阶段精排。
- 默认检索全部记忆，也可以用 `work:`、`home:`、`global:` 限定范围。
- 长期记忆正文保持为可读 Markdown，SQLite 只作为语义索引。
- 可选安装 Windows 每日定时任务，每天 18:00 自动增量更新索引。

## 目录结构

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

记忆根目录按这个顺序解析：

```text
--memory-dir 参数
AGENT_MEMORY_DIR
SESSION_SYNC_MEMORY_DIR
skill 内置兜底路径
```

记忆范围按路径区分：

```text
memory-session\
  *.md        -> global 全局记忆
  work\*.md  -> work 公司/工作记忆
  home\*.md  -> home 家里/个人/本机记忆
```

SQLite 索引内部使用相对记忆根目录的 source key，例如 `work/note.md` 或 `home/note.md`。查询输出时再解析成当前机器上的绝对路径，所以 `.agent-memory` 跟随 `memory-session` 同步到不同本地目录时仍然可移植。

## 安装

克隆到 Codex skills 目录：

```powershell
$dest = "$env:USERPROFILE\.codex\skills\agent-memory"
git clone git@github.com:CycSpring/Agent-memory-skill.git $dest
```

安装或更新后，重启 Codex Desktop，让它重新加载 skill 元数据。

## 凭据

默认读取：

```text
%USERPROFILE%\.codex\auth.json
```

需要包含：

```json
{
  "Embedding_API_KEY": "...",
  "Rerank_API_KEY": "..."
}
```

也可以用环境变量覆盖：

```powershell
$env:AGENT_MEMORY_EMBEDDING_API_KEY = "..."
$env:AGENT_MEMORY_RERANK_API_KEY = "..."
```

不要提交 API key、SQLite 索引库、日志或 deploy key。

## 使用

在 skill 目录下运行：

```powershell
python scripts\memory_cli.py status
python scripts\memory_cli.py index
python scripts\memory_cli.py query "之前怎么设计 memory skill？" --top-k 8
python scripts\memory_cli.py query "work: 客户 RAG 项目怎么定的？" --top-k 8
python scripts\memory_cli.py query "home: Windows Terminal 当时怎么修的？" --top-k 8
```

给其它工具或包装器使用 JSON 输出：

```powershell
python scripts\memory_cli.py query "semantic memory" --format json
```

## 每日索引任务

安装 Windows 计划任务，每天 18:00 自动更新语义索引：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install-daily-index-task.ps1 -MemoryDir "D:\Notes\文档-公司\Markdown文档\memory-session"
```

如果已经设置了 `AGENT_MEMORY_DIR` 或 `SESSION_SYNC_MEMORY_DIR`，可以省略 `-MemoryDir`：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install-daily-index-task.ps1
```

常用任务命令：

```powershell
Get-ScheduledTask -TaskName AgentMemoryDailyIndex
Start-ScheduledTask -TaskName AgentMemoryDailyIndex
Unregister-ScheduledTask -TaskName AgentMemoryDailyIndex -Confirm:$false
```

日志位置：

```text
D:\Temp\agent-memory\daily-index.log
```

## 和 Session Sync 的关系

推荐链路是：

```text
.codex\sessions 原始 JSONL
        -> session-sync 提炼为 Markdown
        -> memory-session Markdown
        -> agent-memory index
        -> 语义记忆
```

不建议直接索引 `.codex\sessions` 原始 JSONL。原始日志通常非常大，包含大量底层工具输出，直接索引会污染语义检索结果。

## 验证

基础检查：

```powershell
python -m py_compile scripts\edgefn_client.py scripts\memory_cli.py scripts\memory_store.py
python %USERPROFILE%\.codex\skills\.system\skill-creator\scripts\quick_validate.py .
```
