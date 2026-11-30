#!/usr/bin/env python3
"""Unified analyzer and fallback handoff loader for the reincarnate skill (v2.0).

Auto-detects Antigravity CLI's transcript.jsonl via ANTIGRAVITY_APP_DATA_DIR and
ANTIGRAVITY_CONVERSATION_ID, writes nothing to disk, and supports two modes:
- LOAD_HANDOFF: if invoked right after rewinding away from a branch containing an
  unlanded reincarnate handoff (fallback when PreInvocation didn't already load
  it), outputs the verbatim untruncated handoff from transcript_full.jsonl.
- ANALYZE: inspects the active branch timeline (excluding abandoned branches),
  git status + git diff --stat, shell-command edit risks, and candidate rewind
  nodes (including the current turn).

Zero external dependencies; compatible with Python 3.9+.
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
        dt = datetime.datetime.fromisoformat(iso_ts.replace("Z", "+00:00"))
        return dt.astimezone().strftime("%H:%M")
    except Exception:
        return iso_ts[11:16] if len(iso_ts) >= 16 else "??:??"


def _run_git(cwd: str, args: List[str]) -> Optional[str]:
    try:
        res = subprocess.run(
            ["git"] + args,
            cwd=cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=3,
            check=False,
        )
        if res.returncode != 0:
            return None
        return res.stdout
    except Exception:
        return None


def _get_git_info(cwd: str) -> Dict[str, Any]:
    if not cwd or not os.path.isdir(cwd):
        return {"is_git_repo": False, "dirty_files": [], "diff_stat": []}
    status_out = _run_git(cwd, ["status", "--short"])
    if status_out is None:
        return {"is_git_repo": False, "dirty_files": [], "diff_stat": []}
    dirty = [ln.rstrip() for ln in status_out.splitlines() if ln.strip()]
    diff_out = _run_git(cwd, ["diff", "--stat"]) or ""
    diff_stat = [ln.rstrip() for ln in diff_out.splitlines() if ln.strip()]
    return {
        "is_git_repo": True,
        "dirty_files": dirty,
        "diff_stat": diff_stat,
    }


def _render_load_text(decision: Dict[str, Any]) -> str:
    handoff = decision["handoff"]
    hid = handoff["id"]
    actual_turn = decision["actual_turn"]
    target_turn = handoff.get("target_turn")
    from_turn = handoff.get("from_turn")
    lines: List[str] = [
        "=== MODE: LOAD_HANDOFF ===",
        f"[reincarnate-landed id={hid} actual_turn={actual_turn}]",
        f"Source step: {handoff.get('source_step_index')} (line {handoff.get('source_line_no')})",
    ]
    if from_turn and target_turn:
        lines.append(f"Origin: Turn #{from_turn} -> Target Turn #{target_turn} (landed at Turn #{actual_turn})")
        if actual_turn != target_turn:
            lines.append(
                f"WARNING: Rewind landed at Turn #{actual_turn} instead of target Turn #{target_turn}. "
                "Verify workspace state and earlier context before editing."
            )
    lines.append("")
    lines.append("=== VERBATIM HANDOFF PROMPT ===")
    lines.append(handoff["body"])
    return "\n".join(lines)


def _render_analyze_text(
    state: Dict[str, Any],
    git_info: Dict[str, Any],
    autoload_decision: Dict[str, Any],
    limit: int,
) -> str:
    lines: List[str] = ["=== MODE: ANALYZE ==="]
    latest_tok = int(state["latest_tokens"])
    win = int(state["context_window"])
    used_pct = float(state["used_percent"])
    eff_thresh_tok = int(state["effective_threshold_tokens"])
    thresh_pct = float(state["threshold_percent"])
    max_tok_cap = int(state["max_tokens_threshold"])

    lines.append("=== Context Usage Summary (Active Branch Only) ===")
    model_line = state["model"]
    if len(state.get("active_models") or []) > 1:
        model_line += f" (mixed models: {', '.join(state['active_models'])}; using min window)"
    lines.append(f"Model:               {model_line}")
    lines.append(
        f"Current usage:       {tl.format_tokens(latest_tok)} / {tl.format_tokens(win)} tokens ({used_pct:.1f}%)"
    )
    cap_desc = f" or {tl.format_tokens(max_tok_cap)} cap" if max_tok_cap > 0 else ""
    lines.append(
        f"Alert threshold:     {thresh_pct:.0f}%{cap_desc} -> effective {tl.format_tokens(eff_thresh_tok)} "
        f"({'ABOVE THRESHOLD' if state['above_threshold'] else 'below threshold'})"
    )
    lines.append(
        f"Active turns:        {len(state['turns'])} "
        f"(active steps: {state['active_steps']}, abandoned branches: {state['abandoned_branch_count']})"
    )
    lines.append(f"Suggested handoff_id: {state['suggested_handoff_id']}")
    if state["compactions"]:
        comp_desc = ", ".join(
            f"turn {c['turn_index']} / step {c['step_index']} ({c['reason']})"
            for c in state["compactions"]
        )
        lines.append(f"Compactions:         {len(state['compactions'])} [{comp_desc}]")
    else:
        lines.append("Compactions:         0")

    if autoload_decision["action"] == "stale" and autoload_decision.get("handoff"):
        h = autoload_decision["handoff"]
        lines.append(
            f"Note:                Unlanded abandoned handoff id={h['id']} exists from an earlier rewind, "
            f"skipped auto-load because {autoload_decision['reason']}."
        )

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
        if git_info["diff_stat"]:
            lines.append("git diff --stat:")
            for item in git_info["diff_stat"][:15]:
                lines.append(f"  {item}")

    lines.append("")
    lines.append(
        "=== Active User Turns (Rewinding to Turn #K keeps Turns 1..K-1 and replaces Turn #K+) ==="
    )
    turns = state["turns"]
    display_turns = turns[-limit:] if limit > 0 and len(turns) > limit else turns
    if len(display_turns) < len(turns):
        lines.append(f"(Showing latest {len(display_turns)} of {len(turns)} active turns)")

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

        flags: List[str] = []
        if tnum == len(turns):
            flags.append("current")
        if not t["after_latest_compaction"]:
            flags.append("pre-compact")
        if t["compacted_in_turn"]:
            flags.append("compacted")
        if t["edited_files"]:
            flags.append(f"turn_edits={len(t['edited_files'])}")
        flags.append(f"edits_from_here={len(t['edits_from_here_onward'])}")
        if t["cmds_from_here_onward"] > 0:
            flags.append(f"cmds_from_here={t['cmds_from_here_onward']}")
        flag_str = " ".join(flags)

        lines.append(
            f"#{tnum:<2} [{ts}] step={t['step_index']:<4} enter={enter_str:>6} ({pct_str}) "
            f"delta={delta_str} [{flag_str}] | {t['preview']}"
        )
        if t["edited_files"]:
            shown = ", ".join(t["edited_files"][:5])
            extra = (
                f" (+{len(t['edited_files']) - 5} more)"
                if len(t["edited_files"]) > 5
                else ""
            )
            lines.append(f"      edited files in turn #{tnum}: {shown}{extra}")
        if t["run_commands"]:
            shown_cmds = "; ".join(t["run_commands"][:3])
            extra_c = (
                f" (+{len(t['run_commands']) - 3} more)"
                if len(t["run_commands"]) > 3
                else ""
            )
            lines.append(f"      shell cmds in turn #{tnum}: {shown_cmds}{extra_c}")

    candidates = state.get("candidates") or []
    lines.append("")
    lines.append(
        "=== Candidate Rewind Nodes (Including Current Turn; Saves >= max(min_reclaim_tokens, 25% of current)) ==="
    )
    if not candidates:
        lines.append(
            "None found (no active turn reclaims significant context; consider /compact or delegating to a subagent)."
        )
    else:
        for c in candidates:
            edits_n = len(c["edits_from_here_onward"])
            cmds_n = int(c["cmds_from_here_onward"])
            if edits_n == 0 and cmds_n == 0:
                edit_note = "no tool edits or shell cmds from here -> double-Esc (chat-only) is safe"
            elif edits_n == 0 and cmds_n > 0:
                edit_note = (
                    f"0 edit_file/write_file, BUT {cmds_n} run_command(s) ran from here -> "
                    "check git status/diff above (neither double-Esc nor /rewind reverts shell-made file changes)"
                )
            else:
                cmd_suffix = (
                    f" + {cmds_n} shell cmd(s) (use git to undo shell-made edits)"
                    if cmds_n > 0
                    else ""
                )
                edit_note = (
                    f"{edits_n} file(s) edited{cmd_suffix} -> "
                    "double-Esc keeps files; /rewind reverts tool-made edits"
                )
            cur_tag = " [CURRENT TURN]" if c.get("is_current_turn") else ""
            lines.append(
                f"- Turn #{c['turn_number']}{cur_tag} [{_format_local_time(c['created_at'])}] "
                f"(enter {tl.format_tokens(int(c['enter_tokens']))} / {c['enter_percent']:.1f}%, "
                f"saves ~{tl.format_tokens(int(c['reclaim_tokens']))} / {c['reclaim_percent']:.1f}%): {edit_note}"
            )
            lines.append(f"    Prompt: \"{c['preview']}\"")

    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Analyze Antigravity CLI active-branch context usage or load an abandoned reincarnate handoff."
    )
    parser.add_argument(
        "--transcript",
        help="Path to transcript.jsonl (auto-detected via ANTIGRAVITY_APP_DATA_DIR & ANTIGRAVITY_CONVERSATION_ID if omitted).",
    )
    parser.add_argument(
        "--cwd",
        default=os.getcwd(),
        help="Workspace directory to inspect git status/diff in (defaults to current directory).",
    )
    parser.add_argument(
        "--model",
        default="",
        help="Optional fallback model name if not present in transcript.",
    )
    parser.add_argument(
        "--mode",
        choices=("auto", "analyze", "load"),
        default="auto",
        help="auto (default): load fresh abandoned handoff if just rewound with /reincarnate, else analyze.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=40,
        help="Maximum recent active turns to display in text mode (default: 40).",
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

    turns = state.get("turns") or []
    latest_is_reincarnate = bool(turns and turns[-1].get("is_reincarnate_cmd"))
    autoload_decision = tl.evaluate_handoff_autoload(
        state,
        incoming_is_reincarnate_cmd=(args.mode == "load" or latest_is_reincarnate),
    )

    should_load = (
        args.mode == "load" and autoload_decision["action"] in ("load", "stale")
    ) or (args.mode == "auto" and autoload_decision["action"] == "load")

    if should_load and autoload_decision.get("handoff"):
        if args.json:
            out = {
                "mode": "LOAD_HANDOFF",
                "decision": autoload_decision,
            }
            sys.stdout.write(json.dumps(out, ensure_ascii=False, indent=2) + "\n")
        else:
            sys.stdout.write(_render_load_text(autoload_decision) + "\n")
        return

    git_info = _get_git_info(args.cwd)
    if args.json:
        out = {
            "mode": "ANALYZE",
            "summary": state,
            "git": git_info,
            "autoload": autoload_decision,
        }
        sys.stdout.write(json.dumps(out, ensure_ascii=False, indent=2) + "\n")
    else:
        sys.stdout.write(
            _render_analyze_text(state, git_info, autoload_decision, args.limit) + "\n"
        )


if __name__ == "__main__":
    main()
