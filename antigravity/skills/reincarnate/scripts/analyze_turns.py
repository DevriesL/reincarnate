#!/usr/bin/env python3
"""Analyze Antigravity CLI conversation turns and token growth for reincarnate rewind selection.

Zero external dependencies; compatible with Python 3.9+.
Does not write any files to disk.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import subprocess
import sys
from typing import Any, Dict, List, Optional

PLUGIN_SCRIPTS_DIR = os.path.abspath(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "scripts")
)
if PLUGIN_SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, PLUGIN_SCRIPTS_DIR)

import transcript_lib as tl  # noqa: E402


def _format_local_time(iso_ts: str) -> str:
    if not iso_ts:
        return "??:??"
    try:
        ts = iso_ts.replace("Z", "+00:00")
        dt = datetime.datetime.fromisoformat(ts)
        local_dt = dt.astimezone()
        return local_dt.strftime("%H:%M")
    except Exception:
        return iso_ts[11:16] if len(iso_ts) >= 16 else "??:??"


def _get_git_status(cwd: str) -> Dict[str, Any]:
    if not cwd or not os.path.isdir(cwd):
        return {"is_git_repo": False, "dirty_files": []}
    try:
        res = subprocess.run(
            ["git", "status", "--short"],
            cwd=cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=3,
            check=False,
        )
        if res.returncode != 0:
            return {"is_git_repo": False, "dirty_files": []}
        lines = [line.rstrip() for line in res.stdout.splitlines() if line.strip()]
        return {"is_git_repo": True, "dirty_files": lines}
    except Exception:
        return {"is_git_repo": False, "dirty_files": []}


def _suggest_candidates(state: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Suggest turns that would reclaim meaningful context (>= 10% window or >= 30k tokens)."""
    latest = int(state["latest_tokens"])
    win = int(state["context_window"])
    turns = state["turns"]
    if latest <= 0 or win <= 0 or len(turns) < 2:
        return []

    candidates: List[Dict[str, Any]] = []
    for turn in turns[:-1]:
        if not turn.get("after_latest_compaction", True):
            continue
        enter_tok = turn.get("enter_tokens")
        if enter_tok is None or enter_tok >= latest:
            continue
        reclaim_tok = latest - int(enter_tok)
        reclaim_pct = (reclaim_tok / float(win)) * 100.0
        if reclaim_pct >= 10.0 or reclaim_tok >= 30000:
            candidates.append(
                {
                    "turn_number": turn["turn_number"],
                    "step_index": turn["step_index"],
                    "enter_tokens": enter_tok,
                    "enter_percent": turn["enter_percent"],
                    "reclaim_tokens": reclaim_tok,
                    "reclaim_percent": reclaim_pct,
                    "edits_from_here_onward": turn["edits_from_here_onward"],
                    "preview": turn["preview"],
                }
            )
    return candidates


def _render_text(state: Dict[str, Any], git_info: Dict[str, Any], limit: int) -> str:
    lines: List[str] = []
    latest_tok = int(state["latest_tokens"])
    win = int(state["context_window"])
    used_pct = float(state["used_percent"])
    thresh = float(state["threshold_percent"])

    lines.append("=== Context Usage Summary ===")
    lines.append(f"Model:           {state['model']}")
    lines.append(
        f"Current usage:   {tl.format_tokens(latest_tok)} / {tl.format_tokens(win)} tokens ({used_pct:.1f}%)"
    )
    lines.append(f"Alert threshold: {thresh:.0f}% ({'ABOVE THRESHOLD' if used_pct >= thresh else 'below threshold'})")
    lines.append(f"Total turns:     {len(state['turns'])} (steps: {state['total_steps']})")
    if state["compactions"]:
        comp_desc = ", ".join(
            f"turn {c['turn_index']} / step {c['step_index']} ({c['reason']})"
            for c in state["compactions"]
        )
        lines.append(f"Compactions:     {len(state['compactions'])} [{comp_desc}]")
    else:
        lines.append("Compactions:     0")

    lines.append("")
    lines.append("=== Workspace Git Status ===")
    if not git_info["is_git_repo"]:
        lines.append("Not a git repository (or git unavailable).")
    elif not git_info["dirty_files"]:
        lines.append("Clean working tree (no uncommitted changes).")
    else:
        dirty = git_info["dirty_files"]
        lines.append(f"Modified/untracked entries: {len(dirty)}")
        for item in dirty[:20]:
            lines.append(f"  {item}")
        if len(dirty) > 20:
            lines.append(f"  ... (+{len(dirty) - 20} more)")

    lines.append("")
    lines.append("=== Historical User Turns (Rewinding to Turn #K keeps Turns 1..K-1 and replaces Turn #K+) ===")
    turns = state["turns"]
    display_turns = turns[-limit:] if limit > 0 and len(turns) > limit else turns
    if len(display_turns) < len(turns):
        lines.append(f"(Showing latest {len(display_turns)} of {len(turns)} turns)")

    for t in display_turns:
        tnum = t["turn_number"]
        ts = _format_local_time(t["created_at"])
        enter_tok = t["enter_tokens"]
        enter_pct = t["enter_percent"]
        delta_tok = t["delta_tokens"]
        if enter_tok is None:
            enter_str = "pending"
            pct_str = "--.-%"
        else:
            enter_str = tl.format_tokens(int(enter_tok))
            pct_str = f"{float(enter_pct):4.1f}%"

        if delta_tok is None:
            delta_str = "   n/a"
        else:
            sign = "+" if delta_tok >= 0 else "-"
            delta_str = f"{sign}{tl.format_tokens(abs(int(delta_tok))):>5}"

        edits_here = len(t["edited_files"])
        edits_after = len(t["edits_from_here_onward"])
        flags: List[str] = []
        if not t["after_latest_compaction"]:
            flags.append("pre-compact")
        if t["compacted_in_turn"]:
            flags.append("compacted")
        if edits_here > 0:
            flags.append(f"turn_edits={edits_here}")
        flags.append(f"edits_from_here={edits_after}")
        flag_str = " ".join(flags)

        lines.append(
            f"#{tnum:<2} [{ts}] step={t['step_index']:<4} enter={enter_str:>6} ({pct_str}) "
            f"delta={delta_str} [{flag_str}] | {t['preview']}"
        )
        if t["edited_files"]:
            shown = ", ".join(t["edited_files"][:5])
            extra = f" (+{len(t['edited_files']) - 5} more)" if len(t["edited_files"]) > 5 else ""
            lines.append(f"      edited files in turn #{tnum}: {shown}{extra}")

    candidates = _suggest_candidates(state)
    lines.append("")
    lines.append("=== Candidate Rewind Nodes (Reclaiming >= 10% window or >= 30k tokens) ===")
    if not candidates:
        lines.append("None found (earlier turns do not reclaim significant context; consider /compact or continuing).")
    else:
        for c in candidates:
            edit_note = (
                "no file edits from here onward -> double-Esc (chat-only) is safe"
                if not c["edits_from_here_onward"]
                else f"{len(c['edits_from_here_onward'])} file(s) edited from here onward -> double-Esc keeps files; /rewind reverts files"
            )
            lines.append(
                f"- Turn #{c['turn_number']} (enter {tl.format_tokens(int(c['enter_tokens']))} / "
                f"{c['enter_percent']:.1f}%, saves ~{tl.format_tokens(int(c['reclaim_tokens']))} / "
                f"{c['reclaim_percent']:.1f}%): {edit_note}"
            )
            lines.append(f"    Prompt: \"{c['preview']}\"")

    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Inspect current Antigravity CLI context usage and historical user turns for reincarnate rewind planning."
    )
    parser.add_argument(
        "--transcript",
        help="Path to transcript.jsonl (auto-detected from ANTIGRAVITY_APP_DATA_DIR & ANTIGRAVITY_CONVERSATION_ID if omitted).",
    )
    parser.add_argument(
        "--cwd",
        default=os.getcwd(),
        help="Workspace directory to check git status in (defaults to current directory).",
    )
    parser.add_argument(
        "--model",
        default="",
        help="Optional fallback model name if not found in transcript.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=40,
        help="Maximum recent turns to display in text mode (default: 40).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output machine-readable JSON instead of text.",
    )
    args = parser.parse_args()

    transcript_path: Optional[str] = args.transcript or tl.auto_find_transcript()
    if not transcript_path or not os.path.isfile(os.path.expanduser(transcript_path)):
        sys.stderr.write(
            "Error: could not locate transcript.jsonl. Pass --transcript <path> explicitly.\n"
        )
        sys.exit(1)

    cfg = tl.load_config()
    state = tl.parse_transcript(transcript_path, fallback_model=args.model, cfg=cfg)
    git_info = _get_git_status(args.cwd)

    if args.json:
        out = {
            "summary": state,
            "git": git_info,
            "candidates": _suggest_candidates(state),
        }
        sys.stdout.write(json.dumps(out, ensure_ascii=False, indent=2) + "\n")
    else:
        sys.stdout.write(_render_text(state, git_info, args.limit) + "\n")


if __name__ == "__main__":
    main()
