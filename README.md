# Reincarnate

English | [简体中文](./README_CN.md)

> **Rewind past the noise. Carry back only verified truth — zero copy-paste, zero temp files.**

**Reincarnate** is a context-hygiene plugin (Skill + Lifecycle Hook) for AI coding agents. When multi-turn brainstorming, dead-end debugging, or exploratory file reads bloat your context window, Reincarnate pauses right before you transition into writing code, pinpoints the cleanest historical turn to rewind to (or offers to delegate coding to a clean subagent), and hands a distilled, verified brief from your **future self** to your **past self**.

Because Antigravity CLI keeps `transcript.jsonl` / `transcript_full.jsonl` append-only across rewinds, **v2.0 requires zero copy-paste and zero temporary files**: after rewinding, you simply type `/reincarnate` and the plugin automatically recovers the full untruncated handoff directly from the branch you just rewound away from.

---

## Supported Agents

| Platform | Directory | Status |
| :--- | :--- | :--- |
| **Antigravity CLI (`agy` / Gemini)** | [`antigravity/`](./antigravity/) | Available (`v2.0.0`) |
| **Claude Code** | `claude-code/` | Planned |

---

## Why Reincarnate?

In real coding sessions, you often spend 10+ turns exploring a codebase, debating architectures, chasing dead ends, and reading unrelated files before finally converging on the right implementation plan. By the time you say *"Okay, let's implement it"*, the context window is filled with rejected ideas and stale file dumps.

Reincarnate solves this with a closed-loop **Future Self → Past Self** workflow:

```text
Long discussion & exploration (context crosses 35% or 200k cap)
        │
        ▼
PreInvocation Hook injects 1 lightweight factual context line
per user turn (only when a worthwhile rewind candidate exists;
stays completely quiet during pure Q&A / discussion)
        │
        ▼
When you transition to coding: Agent pauses & offers 4 choices
  1. Rewind & Auto-Load (Recommended)
  2. Delegate to a clean Subagent (no rewind needed)
  3. Focused /compact <focus>
  4. Code directly in current context
        │  (or run /reincarnate anytime to generate the handoff directly)
        ▼
Single message: rewind target (Turn #K + Esc×2 vs /rewind) + ```reincarnate block
        │
        ▼
Rewind to Turn #K → Type /reincarnate (NO copy-paste!)
        │
        ▼
Hook recovers full untruncated handoff from transcript_full.jsonl's
abandoned branch → Past self verifies target files & codes immediately!
```

---

## Features (Antigravity CLI / Gemini v2.0)

### 1. Zero Copy-Paste Auto-Load (Append-Only Branch Recovery)
- Antigravity CLI appends to `transcript.jsonl` on rewind by rolling `step_index` back rather than truncating the log.
- Reincarnate reconstructs the exact **active branch** and preserves **abandoned branches** cleanly, then recovers the full untruncated handoff from sibling `transcript_full.jsonl`.
- After rewinding to Turn `#K`, just type **`/reincarnate`** — the `PreInvocation` hook (with `reincarnate.py` as fallback) automatically injects the handoff with a `[reincarnate-landed id=...]` dedup marker. No `/copy` required, no risk of forgetting to copy before rewinding, and **zero extra files written to disk**.
- Manual copy-paste from the ```` ```reincarnate ```` code block remains supported as a fallback (with relaxed header matching across the first few lines).

### 2. Lightweight Per-Turn Context Note (No Rigid Band State Machine)
- Replaces fixed warning bands with a clean, stateless per-turn fact note injected on the **first step** of a user turn only when:
  1. Usage crosses the effective threshold (**`35%` or `200k` tokens cap**, whichever comes first — so 1M-window models trigger at 200k instead of waiting until 524k), **AND**
  2. At least one active turn (including the **current turn** for long single-turn exploration) can reclaim `>= max(30k, 25% of current context)`.
- **O(1) tail fast-path**: peeks only the tail of `transcript.jsonl` first, returning in ~20ms even on 10 MB+ logs when below threshold.
- **Conservative multi-model window**: when Orchestrator alternates models (e.g., 512K Neon + 1M Carbon), computes usage against the conservative minimum active window so percentages never oscillate.
- **Subagent-safe**: strictly filters `source == "USER_EXPLICIT"` so internal/subagent conversations are never interrupted.

### 3. Smart Active-Branch & Workspace Analyzer (`reincarnate.py`)
- Excludes abandoned branches from turn numbering, token deltas, and edit counts.
- Tracks both file-editing tools (`edit_file`, `write_file`, etc.) **and** `run_command` shell invocations alongside `git status --short` and `git diff --stat`.
- Distinguishes Antigravity CLI's two rewind modes and warns about shell edits:
  - **Double-press `Esc` on an empty prompt** (v1.5.19+): **chat-only rewind**, leaving workspace files untouched — ideal when no files changed after `T*` or when keeping valid edits.
  - **`/rewind` (alias `/undo`)**: **rewinds chat and reverts tool-made edits** — ideal when discarding experimental code written after `T*`.
  - Explicitly flags when `run_command` ran after `T*` (since neither double-`Esc` nor `/rewind` undoes shell-made file changes).

### 4. Four Practical Choices & Upgraded Handoff Template
- On proactive trigger, asks via interactive menu: **Rewind & Auto-Load** / **Delegate to Subagent** / **Focused `/compact`** / **Continue Directly**.
- On manual `/reincarnate`, outputs rewind instructions + the ```` ```reincarnate ```` block in **one single message**.
- Handoff template preserves: **Turn `#K`'s original request**, **verbatim user quotes**, **settled plan**, **ruled-out dead ends**, **unresolved open questions**, **verified environment facts**, **file index** (explicitly instructing the past self to re-read files before editing rather than blindly trusting line numbers), and **workspace git status**.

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
  "version": "2.0.0",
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
Just work normally in `agy`. During discussion and Q&A, the agent stays silent. Once context crosses the threshold (`35%` or `200k` tokens cap) with a worthwhile rewind candidate and you ask to transition into writing code, the agent pauses before editing and offers the 4-option menu (Rewind & Auto-Load, Subagent, `/compact`, or Continue).

### Manual Trigger
Invoke the skill anytime during a conversation:

```text
/reincarnate
```

*(Depending on your CLI version, it is also available as `/reincarnate:reincarnate`.)*

### Zero Copy-Paste Rewind Flow
1. Review the agent's diagnosis (recommended Turn `#K`, token savings, and `Esc×2` vs `/rewind` guidance) and the generated ```` ```reincarnate ```` handoff block.
2. Execute the recommended rewind (**double-`Esc`** on an empty prompt for chat-only rewind, or **`/rewind`** to also revert tool-made edits) and select Turn `#K`.
3. Overwrite Turn `#K` in the prompt box with **`/reincarnate`** and press Enter — the plugin automatically loads the full handoff from the abandoned branch and starts implementing immediately!

*(Optional fallback: you can still copy the ```` ```reincarnate ```` block and paste it manually after rewinding.)*

---

## Configuration

Customize thresholds or model context windows in `~/.gemini/config/plugins/reincarnate/config.json`:

```json
{
  "threshold_percent": 35,
  "max_tokens_threshold": 200000,
  "min_reclaim_tokens": 30000,
  "min_reclaim_current_percent": 25,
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
| `REINCARNATE_THRESHOLD` | Override alert threshold percentage | `REINCARNATE_THRESHOLD=45` |
| `REINCARNATE_MAX_TOKENS` | Override absolute token cap (`0` disables cap) | `REINCARNATE_MAX_TOKENS=250000` |
| `REINCARNATE_CONTEXT_WINDOW` | Override context window token count | `REINCARNATE_CONTEXT_WINDOW=524288` |

---

## Repository Structure

```text
reincarnate/
├── README.md                                  # English documentation
├── README_CN.md                               # Chinese documentation
├── LICENSE                                    # MIT License
└── antigravity/                               # Antigravity CLI (Gemini) plugin (v2.0)
    ├── README.md                              # Plugin-scoped quick guide
    ├── plugin.json                            # Plugin manifest
    ├── config.json                            # Thresholds & model context windows
    ├── hooks.json                             # PreInvocation hook registration
    ├── scripts/
    │   ├── context_guard.py                   # Auto-load + lightweight context note hook
    │   └── transcript_lib.py                  # Active/abandoned branch parser & handoff recovery
    └── skills/
        └── reincarnate/
            ├── SKILL.md                       # v2.0 skill protocol & handoff template
            └── scripts/
                └── reincarnate.py             # Unified active-branch analyzer & fallback loader
```

---

## License

[MIT](./LICENSE)
