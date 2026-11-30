# Reincarnate

English | [简体中文](./README_CN.md)

> **Rewind past the noise. Carry back only verified truth.**

**Reincarnate** is a context-hygiene plugin (Skill + Lifecycle Hook) for AI coding agents. When multi-turn brainstorming, dead-end debugging, or exploratory file reads bloat your context window, Reincarnate pauses right before you transition into writing code, pinpoints the cleanest historical turn to rewind to, and distills a 100% copy-ready handoff prompt from your **future self** to your **past self**.

Instead of writing code inside a cluttered 60%+ context window—or relying solely on lossy compaction—you rewind to the exact clean inflection point, paste the verified plan, and jump straight into implementation with a fresh, sharp context window.

---

## Supported Agents

| Platform | Directory | Status |
| :--- | :--- | :--- |
| **Antigravity CLI (`agy` / Gemini)** | [`antigravity/`](./antigravity/) | Available |
| **Claude Code** | `claude-code/` | Planned |

---

## Why Reincarnate?

In real coding sessions, you often spend 10+ turns exploring a codebase, debating architectures, chasing dead ends, and reading unrelated files before finally converging on the right implementation plan. By the time you say *"Okay, let's implement it"*, half the context window is filled with rejected ideas and stale file dumps.

Reincarnate solves this with a closed-loop **Future Self → Past Self** workflow:

```text
Long discussion & exploration (context crosses 50%)
        │
        ▼
PreInvocation Hook injects a lightweight watermark signal
(or you manually invoke /reincarnate anytime)
        │
        ▼
Step 1: Analyzer inspects transcript.jsonl + git status
        → Shows token savings, recommended Turn #K, and rewind method
        → Confirms via interactive prompt
        │
        ▼
Step 2: Agent outputs ONLY a 100% pure [reincarnate · ...] prompt
        → Run /copy (zero manual text selection)
        │
        ▼
Rewind to Turn #K (double-Esc or /rewind) → Paste prompt → Code immediately
(Hook & Skill recognize [reincarnate · ...] and skip re-triggering)
```

---

## Features (Antigravity CLI / Gemini)

### 1. Stateless Context Watermark Guard (`PreInvocation` Hook)
- Reads `transcript.jsonl` directly (`input_tokens + cache_read_tokens`) with **zero temporary files** written to disk or `/tmp`.
- Built-in context window mapping for major models (Gemini 4 Neon 512K, Gemini 4 Carbon/Hydrogen/Argon & Gemini 3 1M, Claude 200K, etc.), customizable via `config.json` or environment variables.
- **Progressive alert bands** (`50%`, `65%`, `80%` by default): injects a concise notice at most once per band, never spams every turn, and **automatically resets** when you rewind or run `/compact`.
- **Non-intrusive**: only activates when transitioning from discussion/planning into actual code edits (`edit_file` / `write_file`). Pure Q&A and subagents are left undisturbed.

### 2. Historical Turn & Workspace Analyzer (`analyze_turns.py`)
- Zero-argument script that auto-detects the current conversation's `transcript.jsonl` and inspects `git status`.
- Displays per-turn enter-token percentage, token growth deltas, compaction history, and files edited from each turn onward.
- Automatically distinguishes Antigravity CLI's two rewind modes:
  - **Double-press `Esc` on an empty prompt** (v1.5.19+): **chat-only rewind**, leaving workspace files untouched — recommended when no files were edited after `T*` or when you want to keep valid edits.
  - **`/rewind` (alias `/undo`)**: **rewinds chat and reverts workspace edits** — recommended when discarding experimental/broken code written after `T*`.

### 3. Two-Step Pure `/copy` Handoff
- **Step 1**: Presents context diagnostics (`current % → post-rewind %`), the exact target Turn `#K` (timestamp + opening preview), and the recommended rewind method, then asks for confirmation.
- **Step 2**: Once confirmed, outputs **ONLY** the pure `[reincarnate · ...]` Markdown prompt—no outer code fence, no preamble, no trailing commentary—so Antigravity CLI's native `/copy` command copies the exact prompt cleanly with zero box-selection and zero macOS sandbox clipboard issues.

### 4. Bidirectional Protocol (`Future Self → Past Self`)
- Every handoff prompt begins with `[reincarnate · ...]`.
- After you rewind and paste it back, both `context_guard.py` and `SKILL.md` detect the prefix immediately: the hook suppresses redundant alerts, and the agent trusts the verified design, ruled-out dead ends, and file index to start coding right away.

### 5. Zero Dependencies & Python 3.9+ Compatible
- Pure Python standard library only; works out of the box on macOS and Linux (including Apple's default Python 3.9.6).

---

## Installation (Antigravity CLI / Gemini)

### Prerequisites
- [Antigravity CLI (`agy`)](https://antigravity.google)
- Python 3.9+ (`python3`)

### Method 1: Install via `agy plugin install` (Recommended)

Clone the repository temporarily and let `agy` install the `antigravity/` plugin bundle into `~/.gemini/config/plugins/reincarnate`:

```bash
git clone https://github.com/DevriesL/reincarnate.git /tmp/reincarnate
agy plugin install /tmp/reincarnate/antigravity
rm -rf /tmp/reincarnate
```

### Method 2: Manual Global Install

Copy the `antigravity/` folder directly into Antigravity's global plugins directory:

```bash
git clone https://github.com/DevriesL/reincarnate.git /tmp/reincarnate
mkdir -p ~/.gemini/config/plugins
cp -R /tmp/reincarnate/antigravity ~/.gemini/config/plugins/reincarnate
rm -rf /tmp/reincarnate
```

### Method 3: Project / Workspace Install (Team Sharing)

Install inside a specific repository so teammates automatically inherit the plugin:

```bash
git clone https://github.com/DevriesL/reincarnate.git /tmp/reincarnate
mkdir -p .agents/plugins
cp -R /tmp/reincarnate/antigravity .agents/plugins/reincarnate
rm -rf /tmp/reincarnate
```

### Verify Installation

Run:

```bash
agy plugin list --json
```

You should see `reincarnate` enabled with both its skill and hook registered:

```json
{
  "name": "reincarnate",
  "enabled": true,
  "version": "1.0.0",
  "skills": ["reincarnate"],
  "hooks": ["reincarnate-context-guard"]
}
```

### Update, Toggle, or Uninstall

- **Update**: Re-run the Method 1 commands (`agy plugin install` cleanly replaces the existing installation).
- **Disable / Enable**:
  ```bash
  agy plugin disable reincarnate
  agy plugin enable reincarnate
  ```
- **Uninstall**:
  ```bash
  agy plugin uninstall reincarnate
  ```

---

## Usage

### Automatic Trigger
Just work normally in `agy`. Once your conversation reaches the threshold (default `50%`) and you ask the agent to transition from discussion/exploration into writing or editing code, the agent pauses before modifying files and walks you through the two-step rewind flow.

### Manual Trigger
Invoke the skill anytime during a conversation:

```text
/reincarnate
```

*(Depending on your CLI version, it is also available as `/reincarnate:reincarnate`.)*

### Recommended 3-Step Handoff
1. Review the agent's **Step 1** diagnosis (target Turn `#K`, token savings, and `Esc Esc` vs `/rewind` recommendation) and confirm generating the prompt.
2. When **Step 2** outputs the pure `[reincarnate · ...]` prompt, run **`/copy`** in the CLI *(copy first—rewinding clears the screen!)*.
3. Execute the recommended rewind (**double-`Esc`** on an empty input for chat-only rewind, or **`/rewind`** to also revert workspace edits), select Turn `#K`, paste (`Cmd+V` / `Ctrl+V`) to overwrite Turn `#K`, and press Enter.

---

## Configuration

Customize thresholds or model context windows in `~/.gemini/config/plugins/reincarnate/config.json`:

```json
{
  "threshold_percent": 50,
  "rewarn_bands": [50, 65, 80],
  "default_context_window": 1048576,
  "model_windows": {
    "gemini-4-neon": 524288,
    "orchestrator-(neon)": 524288,
    "gemini-4-carbon": 1048576,
    "gemini-4-hydrogen": 1048576,
    "gemini-4-argon": 1048576,
    "gemini-3": 1048576,
    "gemini-2.5": 1048576,
    "claude": 200000,
    "gpt-oss": 131072
  }
}
```

You can also override settings per session via environment variables without editing `config.json`:

| Environment Variable | Description | Example |
| :--- | :--- | :--- |
| `REINCARNATE_THRESHOLD` | Override alert threshold percentage | `REINCARNATE_THRESHOLD=60` |
| `REINCARNATE_CONTEXT_WINDOW` | Override context window token count | `REINCARNATE_CONTEXT_WINDOW=524288` |

---

## Repository Structure

```text
reincarnate/
├── README.md                                  # English documentation
├── README_CN.md                               # Chinese documentation
├── LICENSE                                    # MIT License
└── antigravity/                               # Antigravity CLI (Gemini) plugin
    ├── README.md                              # Plugin-scoped quick guide
    ├── plugin.json                            # Plugin manifest
    ├── config.json                            # Thresholds & model context windows
    ├── hooks.json                             # PreInvocation hook registration
    ├── scripts/
    │   ├── context_guard.py                   # Stateless context watermark hook
    │   └── transcript_lib.py                  # Shared transcript.jsonl parser
    └── skills/
        └── reincarnate/
            ├── SKILL.md                       # Skill protocol & two-step /copy workflow
            └── scripts/
                └── analyze_turns.py           # Historical turn & git status analyzer
```

---

## License

[MIT](./LICENSE)
