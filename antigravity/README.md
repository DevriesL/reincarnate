# Reincarnate Plugin for Antigravity CLI (v2.0)

This directory is the standalone **Antigravity CLI (`agy`)** plugin bundle for [Reincarnate](https://github.com/DevriesL/reincarnate).

## Quick Install

```bash
git clone https://github.com/DevriesL/reincarnate.git /tmp/reincarnate
agy plugin install /tmp/reincarnate/antigravity
rm -rf /tmp/reincarnate
```

## What's Included

- **Skill**: `skills/reincarnate/SKILL.md` (`/reincarnate`) — guides rewind selection, 4-way handoff choices (rewind & auto-load, delegate to a clean subagent, `/compact`, or continue), and structured `reincarnate` handoff blocks.
- **Hook**: `hooks.json` → `scripts/context_guard.py` (`PreInvocation`) — stateless hook with two jobs:
  1. **Zero copy-paste auto-load**: after rewinding, typing `/reincarnate` recovers the full untruncated handoff directly from the abandoned branch in `transcript_full.jsonl`.
  2. **Lightweight per-turn context note**: O(1) tail peek exits in milliseconds below threshold; once above threshold (`35%` or `200k` tokens cap) with a worthwhile rewind candidate, injects one concise factual line on the first step of each user turn.
- **Unified Script**: `skills/reincarnate/scripts/reincarnate.py` — active-branch timeline analyzer (prunes abandoned branches on `step_index` rollback), `git status` + `git diff --stat`, shell-command edit warnings, current-turn candidates, and fallback handoff loader.
- **Config**: `config.json` — default thresholds and per-model context windows (overridable via `REINCARNATE_THRESHOLD`, `REINCARNATE_MAX_TOKENS`, and `REINCARNATE_CONTEXT_WINDOW`).

For full English and Chinese documentation, see the repository root [`README.md`](../README.md) and [`README_CN.md`](../README_CN.md).
