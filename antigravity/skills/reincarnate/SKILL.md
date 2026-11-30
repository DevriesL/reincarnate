---
name: reincarnate
description: >-
  Guides rewinding to a clean historical turn (or delegating coding to a clean
  subagent) when multi-turn discussion or exploration has bloated the context
  window, and automatically reloads the distilled handoff prompt from
  transcript_full.jsonl after rewinding — zero copy-paste and zero temp files.
  Activate when `[reincarnate-note]` indicates high context usage and you are
  transitioning from discussion into code edits, or when the user runs
  `/reincarnate`. If `[reincarnate-landed` was injected in this turn OR the
  incoming user prompt contains `[reincarnate ·` in its first few lines, you
  are already on the receiving side after rewind — skip rewind evaluation and
  proceed directly to implementation.
---

# Reincarnate v2.0 (Rewind & Auto-Load Verified Context)

Use this skill when a coding conversation has accumulated noisy discussion,
dead-end exploration, or irrelevant file reads, and you are about to transition
into writing code with an elevated context window (default alert threshold:
`35%` or `200k` tokens, whichever comes first, when a rewind point saves at
least `max(30k, 25% of current context)`).

> **Important constraint**: Do **not** write any extra handoff or state files
> to disk (neither in the workspace nor in `/tmp`). Antigravity CLI keeps
> `transcript.jsonl` / `transcript_full.jsonl` append-only across rewinds, so
> after the user rewinds and runs `/reincarnate`, the handoff is recovered
> directly from the abandoned branch with zero copy-paste and zero extra files.

## Bidirectional Protocol: Future Self -> Past Self

### Receiving Side (After Rewind)

You are on the **Receiving side** if ANY of these is true:

1. A `[reincarnate-landed id=...]` system message was already injected in this
   turn by `PreInvocation` (automatic zero-copy-paste load).
2. Running `reincarnate.py` outputs `=== MODE: LOAD_HANDOFF ===` (fallback
   automatic load).
3. The user's message contains `[reincarnate ·` within its first few non-empty
   lines (manual paste fallback).

When on the Receiving side:
- **Do NOT** run `reincarnate.py` again (if already injected by the hook).
- **Do NOT** re-evaluate rewinding, re-debate settled decisions, or re-read
  unrelated files.
- **Accept** the settled plan, verbatim user constraints, and ruled-out dead
  ends directly.
- **Verify code before editing**: re-read any target files you are about to
  edit to confirm exact current lines and symbols (especially after chat-only
  rewinds where workspace files may have changed).
- If the handoff lists any **unresolved open questions**, clarify them before
  guessing; otherwise jump straight into the immediate instructions.

### Sending Side (Before Rewind)

**Run the Sending side** when:
1. You are the main interactive agent AND `[reincarnate-note]` reported
   elevated context usage AND you are now transitioning from discussion /
   planning into actual code edits (`edit_file` / `write_file`).
2. The user explicitly invokes `/reincarnate` (or `/reincarnate:reincarnate`)
   or asks to evaluate rewinding.

**Do NOT interrupt** when:
- You are on the Receiving side (see above).
- The user is still doing pure Q&A, brainstorming, or code reading without
  asking to write/edit code yet.
- The user already declined rewinding in this conversation.
- You are running as a subagent.

---

## Step-by-Step Procedure (Sending Side)

### 1. Pause Before Modifying Code

Do **not** call `edit_file` or `write_file` yet. Inspect the active branch
timeline first.

### 2. Run the Unified Reincarnate Script

Run [`scripts/reincarnate.py`](./scripts/reincarnate.py) (auto-detects the
current conversation's `transcript.jsonl` via `ANTIGRAVITY_APP_DATA_DIR` and
`ANTIGRAVITY_CONVERSATION_ID`, excludes abandoned branches, and writes nothing
to disk):

```bash
python3 ~/.gemini/config/plugins/reincarnate/skills/reincarnate/scripts/reincarnate.py --cwd "<active_workspace_dir>"
```

If the plugin is installed in a project workspace (e.g.,
`.agents/plugins/reincarnate/`) or another custom path, resolve
[`./scripts/reincarnate.py`](./scripts/reincarnate.py) relative to this
`SKILL.md`'s directory. If auto-detection fails, pass
`--transcript "<transcript_path>"` explicitly
(`<appDataDir>/brain/<conversation-id>/.system_generated/logs/transcript.jsonl`).

> If the script prints `=== MODE: LOAD_HANDOFF ===`, switch immediately to the
> **Receiving Side** instructions above and execute the recovered handoff!

### 3. Check Whether Rewinding Is Worthwhile

- **Skip rewind and report honestly** if no active candidate turn reclaims
  meaningful space (for example, context is still low, Turn 1 already consumed
  almost everything, or a recent `/compact` already collapsed history). In that
  case, suggest `/compact <focus>`, delegating implementation to a subagent, or
  continuing directly.
- **Otherwise**, pick the cleanest inflection turn `T*` from the active branch
  candidates (**note**: the **current turn** `#N` is also a valid candidate if
  long autonomous tool exploration happened inside this single turn!).

### 4. Select Turn `#K` and Rewind Method

Remember exact Antigravity CLI rewind semantics:

- Rewinding to **Turn `#K`** **preserves Turns `1..(K-1)`** and **replaces Turn
  `#K` and everything after it** (loading Turn `#K`'s text into the prompt box
  for the user to overwrite with `/reincarnate`).
- Pick `T*` (`#K`) as the first active turn where the noisy detour, rejected
  debate, or heavy irrelevant reading started (avoid `pre-compact` turns when a
  post-compaction candidate exists).
- Choose the CLI rewind method from `edits_from_here_onward`,
  `cmds_from_here_onward`, and `git status` / `git diff --stat`:
  - **空输入框双击 `Esc`**（全屏模式选到该节点按 `r`，行内模式直接选中回车）—— **纯聊天回退，不动磁盘文件**。适用于：`T*` 之后没有修改文件，**或**希望保留已做的有效改动。
  - **`/rewind`**（别名 `/undo`）—— **回退对话并尝试回滚工具写入的文件**。适用于：希望丢弃 `T*` 之后通过 `edit_file`/`write_file` 写的试错代码。
  - **⚠️ Shell 命令修改警告**：如果 `cmds_from_here_onward > 0`，必须明确提醒用户：`run_command` 执行的脚本/命令对磁盘文件的修改**不会被双击 `Esc` 或 `/rewind` 自动撤销**（超过 1 MiB 的单文件 diff 也不会被 `/rewind` 还原），需结合上面 `git status` / `git diff --stat` 用 `git` 兜底。

### 5. Choose Interaction Flow (Auto-Suggested vs Manual `/reincarnate`)

- **If proactively triggered via `[reincarnate-note]`** (user did NOT type
  `/reincarnate`):
  1. Present a concise diagnosis in the user's language (default Chinese when
     the user writes in Chinese):
     - **水位诊断**：当前占用 → 回退到 Turn `#K` 后占用（预计释放）
     - **建议回退节点**：**Turn `#K`（HH:MM）** — 原文开头预览
     - **回退方式**：双击 `Esc` vs `/rewind`（附简短原因与 shell 改文件提示）
  2. Call `ask_question` with 4 clear choices (single-select):
     - `question`: `"当前上下文已膨胀，动手写代码前你想怎么处理？"` (or English equivalent)
     - `options`:
       - `"(Recommended) 回退并自动载入交接（我先输出交接块，你回退后打 /reincarnate 自动恢复）"`
       - `"交给子 agent 在干净上下文实现（不回退当前对话，交接直接作为子 agent 任务）"`
       - `"用 /compact <focus> 压缩当前上下文（有损摘要，不回退）"`
       - `"不用回退，直接就在当前上下文开始写代码"`
  3. Act strictly on the user's choice in Step 6.

- **If explicitly invoked by the user via `/reincarnate`** (or `/reincarnate:reincarnate`):
  - Skip the confirmation `ask_question` and go straight to **Step 6 → Option A**
    in a single response (unless there are no worthwhile rewind candidates, in
    which case report honestly and offer alternatives).

### 6. Execute the Selected Path

#### Option A: Emit Rewind Instructions + Auto-Loadable `reincarnate` Block (Single Message)

In **one single reply**, output:

1. **Concise Rewind Guide**:
   - **水位诊断**：当前占用 → 回退后占用（预计释放）
   - **建议回退节点**：**Turn `#K`（HH:MM）** — 原文开头预览
   - **回退方式**：**空输入框双击 `Esc`** 或 **`/rewind`**（含原因与 `run_command` 修改文件提醒）
   - **零复制恢复步骤**：直接执行回退到 Turn `#K`（覆盖原输入框文本），输入 **`/reincarnate`**（或 `/reincarnate:reincarnate`）回车，插件会自动从日志中被放弃的分支无损载入下方交接并立即开工！（无需复制粘贴；若需手动兜底，也可直接复制下方代码块。）
2. **Handoff Block** inside a fenced ```` ```reincarnate ```` code block,
   using the `Suggested handoff_id` printed by `reincarnate.py` and exact turn
   numbers `Turn #N → #K`:

````markdown
```reincarnate
[reincarnate · id=<handoff_id> · Turn #N → #K]
以下内容由你在后续多轮讨论与代码核实后通过 reincarnate Skill 提炼，用户随后回退至此节点以清除中间试错与无关阅读。请直接采纳以下已敲定的决策与约束，无需重新讨论或重查无关代码，也不要再次触发回退建议；涉及具体代码行号或符号时，动手编辑前先读一遍目标文件确认当前内容。

### 用户原话与第 K 轮原始需求
- 第 K 轮原需求：（回退会替换 Turn #K 原文，这里完整保留该轮原始任务诉求）
- 关键用户原话逐字引用（防转述丢失约束）：
  > "..."

### 任务目标与验收标准
- ...

### 最终敲定的实现方案
- ...

### 已排除方向与避坑约束
- ...

### 未决问题（若有，动手前需确认，勿自行猜测）
- 无 / ...

### 已核实的环境事实
- （运行环境、语言/工具版本、构建与测试命令、关键配置或标志）

### 关键代码索引（编辑前先读确认）
- `path/to/file`: 职责、关键符号与大致位置（只保留真正相关的文件）

### 当前工作区状态
- （说明磁盘文件是否已有保留改动、git status 摘要，或保持干净）

### 立即执行指令
- 请直接基于以上已验证结论开始实现，编辑目标文件前先读取确认最新内容，完成后运行 `<验证命令/测试>`。
```
````

#### Option B: Delegate to a Clean Subagent (No Rewind)

Distill the exact same high-signal handoff brief (user quotes, settled plan,
ruled-out dead ends, environment facts, file index, verification commands) and
immediately invoke `invoke_subagent(TypeName="self", Role="Clean Context Implementer", Prompt=...)`
so implementation and verification run in a fresh context window without
rewinding the current conversation.

#### Option C: Focused `/compact`

Output a tailored one-line `/compact <focus>` command summarizing exactly what
decisions, constraints, file paths, and next steps must survive compaction so
the user can run it directly.

#### Option D: Proceed Directly

Do not emit a handoff block; immediately proceed with writing/editing code in
the current conversation.
