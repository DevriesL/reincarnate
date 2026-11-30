# Reincarnate Plugin for Antigravity CLI

This directory is the standalone **Antigravity CLI (`agy`)** plugin bundle for [Reincarnate](https://github.com/DevriesL/reincarnate).

## Quick Install

```bash
git clone https://github.com/DevriesL/reincarnate.git /tmp/reincarnate
agy plugin install /tmp/reincarnate/antigravity
rm -rf /tmp/reincarnate
```

## What's Included

- **Skill**: `skills/reincarnate/SKILL.md` (`/reincarnate`) — guides two-step diagnosis, target turn selection, and 100% pure `/copy`-ready handoff prompt generation.
- **Hook**: `hooks.json` → `scripts/context_guard.py` (`PreInvocation`) — stateless context usage monitor with progressive alert bands (`50%`, `65%`, `80%`).
- **Analyzer**: `skills/reincarnate/scripts/analyze_turns.py` — inspects `transcript.jsonl` turn deltas, compactions, edited files, and `git status`.
- **Config**: `config.json` — default thresholds and per-model context window sizes (overridable via `REINCARNATE_THRESHOLD` and `REINCARNATE_CONTEXT_WINDOW`).

For full English and Chinese documentation, see the repository root [`README.md`](../README.md) and [`README_CN.md`](../README_CN.md).
