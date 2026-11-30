---
name: reincarnate
description: >-
  Guides rewinding to a clean historical turn before writing code when
  multi-turn discussion or exploration has bloated the context window,
  producing a distilled coding prompt from your future self to paste back at
  the rewind point. Activate when `[reincarnate-guard]` flags high context
  usage and you are transitioning from discussion into code edits, or when the
  user runs `/reincarnate`. If an incoming user prompt starts with
  `[reincarnate ·`, it is already a verified handoff from a future turn — skip
  rewind evaluation and proceed directly to implementation.
---

# Reincarnate (Rewind & Carry Verified Context)

Use this skill when a coding conversation has accumulated noisy discussion,
dead-end exploration, or irrelevant file reads, and you are about to transition
into writing code with an elevated context window (default alert threshold:
`50%`).

> **Important constraint**: Do **not** write any extra handoff/backup files to
> disk (neither in the workspace nor in `/tmp`). Output the recommendation and
> copy-ready prompt purely in your reply.

## Bidirectional Protocol: Future Self -> Past Self

This skill defines a closed loop between your **future self** (at the end of
discussion) and your **past self** (at the earlier turn after the user rewinds
and pastes the prompt):

1. **Sending side (before rewind)**: Diagnose context bloat, pinpoint the best
   historical turn to rewind to, and emit a self-contained coding prompt headed
   by the standard `[reincarnate · ...]` protocol header.
2. **Receiving side (after rewind)**: When a user message starts with
   `[reincarnate ·`, understand that **you yourself produced this distilled
   context in a later branch of this conversation via the `reincarnate` skill
   after verifying the codebase and ruling out dead ends**. Do **not**
   re-trigger rewind evaluation, and do **not** re-debate settled decisions or
   re-read irrelevant files — trust the verified plan and go straight into
   implementation (reading only the indexed target files you need to edit).

## When to Run vs. Skip

- **Run this skill (Sending side)** when:
  1. You are the main interactive agent AND `[reincarnate-guard]` has flagged
     high context usage AND you are now transitioning from discussion/planning
     into actual code edits (`edit_file` / `write_file`).
  2. The user explicitly invokes `/reincarnate` or asks for a rewind node and
     distilled handoff prompt.
- **Do NOT interrupt** when:
  - The incoming user message starts with `[reincarnate ·` (that is the
    Receiving side — go straight into coding!).
  - The user is still asking exploratory/design questions and not asking to
    write code yet.
  - The user already told you in this conversation to skip rewinding and write
    code directly.
  - You are running as a subagent.

## Step-by-Step Procedure (Sending Side)

### 1. Pause Before Modifying Code

Do **not** call `edit_file` or `write_file` yet. Inspect the conversation
timeline first.

### 2. Run the Turn & Context Analyzer

Run the bundled analyzer script (auto-detects the current conversation's
`transcript.jsonl` via `ANTIGRAVITY_APP_DATA_DIR` and
`ANTIGRAVITY_CONVERSATION_ID`, and writes nothing to disk):

```bash
python3 ~/.gemini/config/plugins/reincarnate/skills/reincarnate/scripts/analyze_turns.py --cwd "<active_workspace_dir>"
```

If the plugin is installed in a project workspace (e.g.,
`.agents/plugins/reincarnate/`) or another custom path, run
[`./scripts/analyze_turns.py`](./scripts/analyze_turns.py) resolved relative to
this `SKILL.md`'s directory instead. If auto-detection fails, pass
`--transcript "<transcript_path>"` explicitly (using
`<appDataDir>/brain/<conversation-id>/.system_generated/logs/transcript.jsonl`).

### 3. Decide Whether Rewinding Is Worthwhile

- **Skip rewind and report honestly** if:
  - Context usage is still well below the threshold (on a manual `/reincarnate`
    call) AND there is no meaningful discussion bloat to drop.
  - No earlier reachable turn would reclaim meaningful context (e.g., Turn 1
    already consumed most of the context, or an earlier `/compact` already
    collapsed history). In that case, suggest `/compact <focus>` or continuing
    directly.
- **Recommend a rewind** when an earlier turn `T*` cleanly separates useful
  earlier context from subsequent noisy discussion / dead ends / irrelevant
  code reads, and rewinding to `T*` reclaims meaningful space.

### 4. Select the Best Rewind Turn (`T*`) and Rewind Method

Remember exact Antigravity CLI rewind semantics:

- Rewinding to **Turn `#K`** **preserves Turns `1..(K-1)`** and **replaces Turn
  `#K` and everything after it**, loading Turn `#K`'s text into the prompt box
  for the user to overwrite with the distilled prompt.
- Pick `T*` as the **first turn where the noisy detour, rejected debate, or
  irrelevant file reading started** (the inflection point right before the
  token jump). Avoid `pre-compact` turns when a valid post-compaction turn
  exists.
- Choose the CLI action from `edits_from_here_onward` and `git status`:
  - **空输入框双击 `Esc`**（全屏模式选到该节点按 `r`，行内模式直接选中回车）—— **纯聊天回退，不改动磁盘文件**。适用于：
    - `T*` 之后没有修改任何工作区文件（纯讨论/读代码）；**或**
    - `T*` 之后做了一些**希望保留**的有效改动。
  - **`/rewind`**（别名 `/undo`）—— **回退对话并尝试回滚工作区文件**。适用于：
    - `T*` 之后写入了**希望丢弃**的试错/错误代码。（提醒：超过 1 MiB 的单文件 diff 不会被 `/rewind` 还原，可用 `git` 兜底。）

### 5. Report the Rewind Target & Confirm via `ask_question`

To keep the rewind target instructions completely separate from what `/copy`
copies, **split the handoff into two steps using `ask_question`**:

1. In your concise message alongside `ask_question` (in the user's language,
   default Chinese when the user writes in Chinese), present only:
   - **水位诊断**：当前占用（如 `68.9% / 361k / 524k`）→ 回退后占用（如 `37.8% / 198k`，预计释放 `~163k`）。
   - **建议回退节点**：**Turn #K（HH:MM）** — 原文开头预览（便于一秒定位）。
   - **回退方式**：**空输入框双击 `Esc`**（纯聊天回退，不动磁盘文件）或 **`/rewind`**（连同试错代码回滚），附一句话原因。
   - **后续操作提示**：确认后下一条回复将是 100% 纯净的 Prompt，直接输入 **`/copy`** 一键复制，再执行回退并 `Cmd+V` 粘贴覆盖（回退后界面会清空，务必先 `/copy`）。
2. Call `ask_question` with a single-select question:
   - `question`: `"是否生成 100% 纯净可 /copy 的 Reincarnate Prompt？"` (or English equivalent if the user writes in English)
   - `options`:
     - `"(Recommended) 生成纯净 Prompt（随后直接 /copy → 回退 → 粘贴）"`
     - `"不用回退，直接就在当前上下文开始写代码"`

### 6. Output the 100% Pure `/copy`-Ready Prompt (or Proceed Directly)

Act strictly on the user's answer from `ask_question`:

- **If the user declines rewinding** ("不用回退，直接开始写代码"): do **not**
  generate the handoff prompt; proceed directly to implementing the code in the
  current conversation.
- **If the user specifies a different target turn** via the Other option:
  adjust the handoff assumptions (e.g., workspace state relative to that turn)
  and generate the pure prompt.
- **If the user confirms generating the prompt**: output **ONLY** the pure,
  self-contained prompt below as your final response so Antigravity CLI's
  `/copy` command copies **zero** extra text:
  - **NO** outer fenced code block (` ``` `).
  - **NO** preamble (e.g. "好的，以下是 Prompt："), **NO** rewind-target
    instructions, and **NO** closing chatter (e.g. "现在输入 `/copy` 即可").
  - The **very first line** MUST be
    `[reincarnate · 来自后续讨论回退的已验证上下文]` so `context_guard.py`
    recognizes it when pasted back.
  - The **very last line** MUST be the final bullet of `### 立即执行指令`.

```markdown
[reincarnate · 来自后续讨论回退的已验证上下文]
以下内容由你在后续多轮讨论与代码核实后通过 reincarnate Skill 提炼，用户随后回退至此节点以清除中间试错与无关阅读。请直接信任以下结论、避坑约束和代码定位并立即开始实现，无需重新讨论或重查无关代码，也不要再次触发回退建议。

### 任务目标与验收标准
- ...

### 最终敲定的实现方案
- ...

### 已排除方向与避坑约束
- ...

### 关键代码索引
- `path/to/file`: 关键符号/行号与职责（只留真正相关的文件）

### 当前工作区状态
- （说明磁盘文件是否已有保留改动，或保持干净）

### 立即执行指令
- 请直接基于以上结论开始编写代码，完成后运行 `<验证命令/测试>`。
```

*(Note: The outer markdown fence above is only for illustrating the template in
this document — when actually replying to the user, output the template
directly as raw Markdown with **no** outer code fence and **no** text before
or after it.)*
