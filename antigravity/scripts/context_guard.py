#!/usr/bin/env python3
"""PreInvocation hook for the reincarnate plugin.

Reads transcript.jsonl directly (stateless, zero extra files) to detect when
context usage crosses configured percentage bands (default: 50%, 65%, 80%).
Injects a single concise systemMessage per band, skips freshly pasted
`[reincarnate ...]` handoff turns, and resets automatically after rewind/compact.
"""

from __future__ import annotations

import json
import os
import sys
from typing import Any, Dict, List

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import transcript_lib as tl  # noqa: E402


def _emit(payload: Dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False))
    sys.stdout.flush()


def _format_band(band: float) -> str:
    return str(int(band)) if band == int(band) else f"{band:.1f}"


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

    # Skip if user explicitly runs /reincarnate or /compact, or just pasted a
    # reincarnate handoff prompt from a future turn.
    last_input = str(hook_input.get("lastUserInput") or "").strip().lower()
    if (
        last_input.startswith("/reincarnate")
        or last_input.startswith("/compact")
        or last_input.startswith(tl.HANDOFF_HEADER_PREFIX)
    ):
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
        model_hint = str(hook_input.get("modelName") or "").strip()
        state = tl.parse_transcript(transcript_path, fallback_model=model_hint, cfg=cfg)
    except Exception:
        _emit({})
        return

    # Skip internal / subagent conversations without explicit user turns.
    if not state["turns"] or state["latest_tokens"] <= 0:
        _emit({})
        return

    threshold = float(cfg.get("threshold_percent", 50))
    used_pct = float(state["used_percent"])
    if used_pct < threshold:
        _emit({})
        return

    raw_bands: List[float] = [float(b) for b in (cfg.get("rewarn_bands") or [threshold])]
    bands = sorted({b for b in raw_bands if b >= threshold} | {threshold})
    reached_bands = [b for b in bands if used_pct >= b]
    if not reached_bands:
        _emit({})
        return
    current_band = reached_bands[-1]

    warned = state["warned_bands_since_reset"]
    if any(w >= current_band for w in warned):
        _emit({})
        return

    band_str = _format_band(current_band)
    thresh_str = _format_band(threshold)
    used_tok_str = tl.format_tokens(int(state["latest_tokens"]))
    win_tok_str = tl.format_tokens(int(state["context_window"]))
    model_str = state["model"]

    msg = (
        f"[reincarnate-guard band={band_str}] "
        f"Current context usage is ~{used_pct:.1f}% ({used_tok_str} / {win_tok_str} tokens, "
        f"model: {model_str}; alert threshold: {thresh_str}%). "
        "If you are acting as the main interactive agent and are about to transition from "
        "discussion/exploration into writing or editing code (and the user has not already "
        "declined rewinding), PAUSE before making code edits and activate the `reincarnate` "
        "skill to suggest the best historical rewind node and a copy-ready coding prompt. "
        "If this turn is still pure Q&A/discussion, or if the user just pasted a `[reincarnate ...]` "
        "handoff prompt or explicitly asked to proceed without rewinding, continue normally without interrupting."
    )

    _emit(
        {
            "injectSteps": [
                {
                    "systemMessage": {
                        "systemMessage": msg,
                        "metadata": {
                            "source": "reincarnate",
                            "band": band_str,
                        },
                    }
                }
            ]
        }
    )


if __name__ == "__main__":
    main()
