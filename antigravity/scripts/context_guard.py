#!/usr/bin/env python3
"""PreInvocation hook for the reincarnate plugin (v2.0).

Stateless (zero extra files written to disk) with two responsibilities:
1. Auto-load handoff after rewind: when the user rewinds and submits
   `/reincarnate` (or `/reincarnate:reincarnate`), detects the freshly abandoned
   branch in transcript.jsonl, recovers the full untruncated handoff from
   transcript_full.jsonl, and injects it directly with a `[reincarnate-landed]`
   dedup marker — zero copy-paste required.
2. Lightweight factual context note: on the first invocation of each normal
   user turn, uses an O(1) tail peek to exit immediately if below threshold;
   when usage crosses the threshold AND a worthwhile rewind candidate exists,
   injects a single factual status line so the model knows exact usage at the
   moment discussion transitions into coding (no rigid band state machine).
"""

from __future__ import annotations

import datetime
import json
import os
import sys
from typing import Any, Dict, Optional

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import transcript_lib as tl  # noqa: E402


def _emit(payload: Dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False))
    sys.stdout.flush()


def _format_local_time(iso_ts: str) -> str:
    if not iso_ts:
        return "??:??"
    try:
        dt = datetime.datetime.fromisoformat(iso_ts.replace("Z", "+00:00"))
        return dt.astimezone().strftime("%H:%M")
    except Exception:
        return iso_ts[11:16] if len(iso_ts) >= 16 else "??:??"


def _parse_int(val: Any) -> Optional[int]:
    if val is None or val == "":
        return None
    try:
        return int(val)
    except (TypeError, ValueError):
        return None


def _is_first_step_of_turn(
    state: Dict[str, Any],
    last_user_input: str,
    invocation_num: Optional[int],
) -> bool:
    if invocation_num is not None and invocation_num > 1:
        return False
    if state.get("last_active_is_reincarnate_note"):
        return False
    turns = state.get("turns") or []
    if not turns:
        return False
    if not state.get("has_planner_after_last_user"):
        return not state.get("has_note_after_last_user")
    last_logged = tl.normalize_ws(turns[-1].get("raw_text") or "")
    incoming = tl.normalize_ws(last_user_input)
    if incoming and last_logged and incoming != last_logged:
        return True
    if state.get("last_active_is_final_planner"):
        return True
    return False


def _handle_reincarnate_command(
    transcript_path: str,
    model_hint: str,
    initial_num_steps: Optional[int],
    cfg: Dict[str, Any],
) -> None:
    """Auto-load an abandoned handoff if the user just rewound and ran /reincarnate."""
    tail = tl.fast_tail_peek(transcript_path)
    last_step = tail.get("last_step_index")
    virtual_rewind_step: Optional[int] = None
    if (
        initial_num_steps is not None
        and isinstance(last_step, int)
        and 0 <= initial_num_steps < last_step
    ):
        virtual_rewind_step = initial_num_steps

    state = tl.parse_transcript(
        transcript_path,
        fallback_model=model_hint,
        cfg=cfg,
        virtual_rewind_step=virtual_rewind_step,
    )
    decision = tl.evaluate_handoff_autoload(state, incoming_is_reincarnate_cmd=True)
    if decision["action"] != "load":
        _emit({})
        return

    handoff = decision["handoff"]
    hid = handoff["id"]
    actual_turn = decision["actual_turn"]
    target_turn = handoff.get("target_turn")
    from_turn = handoff.get("from_turn")

    mismatch_note = ""
    if target_turn is not None and actual_turn != target_turn:
        mismatch_note = (
            f"\nNote: this handoff targeted Turn #{target_turn}, while the current "
            f"rewind landed at Turn #{actual_turn}. Check workspace state and "
            "earlier turns before editing."
        )

    origin_desc = f"Turn #{from_turn} -> #{target_turn}" if (from_turn and target_turn) else f"landed at Turn #{actual_turn}"
    msg = (
        f"[reincarnate-landed id={hid} origin=\"{origin_desc}\" actual_turn={actual_turn}]\n"
        "You are on the RECEIVING side of a reincarnate rewind. The verified handoff "
        "below was automatically recovered from your abandoned future branch in "
        "transcript_full.jsonl — do NOT run reincarnate.py, do NOT re-evaluate rewinding, "
        "and do NOT re-debate settled decisions. Accept the settled plan and constraints, "
        "re-read any target code files before editing to confirm exact current lines, "
        "and proceed directly with the immediate instructions."
        f"{mismatch_note}\n\n"
        f"{handoff['body']}"
    )
    _emit(
        {
            "injectSteps": [
                {
                    "systemMessage": {
                        "systemMessage": msg,
                        "metadata": {
                            "source": "reincarnate",
                            "event": "handoff_landed",
                            "handoff_id": hid,
                        },
                    }
                }
            ]
        }
    )


def main() -> None:
    try:
        raw_stdin = sys.stdin.read().strip()
        if not raw_stdin:
            _emit({})
            return
        hook_input = json.loads(raw_stdin)
        if not isinstance(hook_input, dict):
            _emit({})
            return
    except Exception:
        _emit({})
        return

    last_input = str(hook_input.get("lastUserInput") or "").strip()
    invocation_num = _parse_int(hook_input.get("invocationNum"))
    initial_num_steps = _parse_int(hook_input.get("initialNumSteps"))

    # Fast-exit on /compact or manually pasted [reincarnate ...] handoff.
    if tl.is_compact_command(last_input) or tl.contains_handoff_header(last_input):
        _emit({})
        return

    transcript_path = str(hook_input.get("transcriptPath") or "").strip()
    if not transcript_path:
        _emit({})
        return
    transcript_path = os.path.expanduser(transcript_path)
    if not os.path.isfile(transcript_path):
        _emit({})
        return

    try:
        cfg = tl.load_config()
    except Exception:
        _emit({})
        return

    model_hint = str(hook_input.get("modelName") or "").strip()

    # Path 1: User invoked /reincarnate — check for fresh rewind auto-load.
    if tl.is_reincarnate_command(last_input):
        if invocation_num is not None and invocation_num > 1:
            _emit({})
            return
        try:
            _handle_reincarnate_command(
                transcript_path=transcript_path,
                model_hint=model_hint,
                initial_num_steps=initial_num_steps,
                cfg=cfg,
            )
        except Exception:
            _emit({})
        return

    # Path 2: Normal user turn — only run on first invocation of the turn.
    if invocation_num is not None and invocation_num > 1:
        _emit({})
        return

    # O(1) tail fast-path: skip full parse if latest tokens are well below threshold.
    try:
        tail = tl.fast_tail_peek(transcript_path)
        tail_tok = int(tail.get("latest_tokens") or 0)
        if tail_tok <= 0:
            _emit({})
            return
        tail_model = str(tail.get("latest_model") or model_hint)
        tail_win = tl.resolve_context_window(tail_model, cfg)
        # Be conservative in fast-path: check against both tail model window and
        # smallest configured window in case Orchestrator alternated models.
        min_cfg_win = min(
            [tail_win]
            + [int(v) for v in (cfg.get("model_windows") or {}).values() if int(v) > 0]
        )
        if not tl.is_above_threshold(tail_tok, min_cfg_win, cfg):
            _emit({})
            return

        state = tl.parse_transcript(
            transcript_path, fallback_model=model_hint, cfg=cfg
        )
    except Exception:
        _emit({})
        return

    # Skip internal / subagent transcripts with no explicit user turns.
    if not state["turns"] or state["latest_tokens"] <= 0:
        _emit({})
        return

    if not _is_first_step_of_turn(state, last_input, invocation_num):
        _emit({})
        return

    if not state["above_threshold"]:
        _emit({})
        return

    candidates = state.get("candidates") or []
    if not candidates:
        # Don't wake the agent up if no rewind point would reclaim meaningful space.
        _emit({})
        return

    # Pick the candidate reclaiming the most context (earliest high-saving turn)
    # and also surface the sharpest single-turn jump if different.
    best = max(candidates, key=lambda c: c["reclaim_tokens"])
    used_tok_str = tl.format_tokens(int(state["latest_tokens"]))
    win_tok_str = tl.format_tokens(int(state["context_window"]))
    used_pct = float(state["used_percent"])
    best_ts = _format_local_time(str(best.get("created_at") or ""))
    best_enter = tl.format_tokens(int(best["enter_tokens"]))
    best_save = tl.format_tokens(int(best["reclaim_tokens"]))
    best_preview = str(best.get("preview") or "")[:45]

    model_desc = state["model"]
    if len(state.get("active_models") or []) > 1:
        model_desc = f"{state['model']} (conservative min window {win_tok_str})"

    msg = (
        f"{tl.CONTEXT_NOTE_MARKER} Context ~{used_tok_str} / {win_tok_str} "
        f"({used_pct:.1f}%, {model_desc}); "
        f"top rewind candidate: Turn #{best['turn_number']} "
        f"({best_ts} \"{best_preview}\", enter {best_enter}, saves ~{best_save}). "
        "Stay silent during pure Q&A/discussion. Only if this turn transitions from "
        "discussion into writing/editing code (and the user has not already declined "
        "rewinding in this conversation), pause before editing and activate the "
        "`reincarnate` skill."
    )

    _emit(
        {
            "injectSteps": [
                {
                    "systemMessage": {
                        "systemMessage": msg,
                        "metadata": {
                            "source": "reincarnate",
                            "event": "context_note",
                        },
                    }
                }
            ]
        }
    )


if __name__ == "__main__":
    main()
