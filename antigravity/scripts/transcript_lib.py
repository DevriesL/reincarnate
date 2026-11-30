#!/usr/bin/env python3
"""Shared utilities for parsing Antigravity CLI transcript.jsonl logs.

Zero external dependencies; compatible with Python 3.9+.
"""

from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, List, Optional, Set, Tuple

DEFAULT_CONFIG: Dict[str, Any] = {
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
        "gpt-oss": 131072,
    },
}

EDIT_TOOL_NAMES: Set[str] = {
    "edit_file",
    "write_file",
    "replace_file_content",
    "multi_replace_file_content",
    "write_to_file",
    "apply_patch",
    "notebook_edit",
}

HANDOFF_HEADER_PREFIX = "[reincarnate"
GUARD_MARKER_RE = re.compile(r"\[reincarnate-guard\s+band=(\d+(?:\.\d+)?)\]")
USER_REQUEST_RE = re.compile(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", re.DOTALL)
METADATA_STRIP_RE = re.compile(
    r"<(?:ADDITIONAL_METADATA|USER_SETTINGS_CHANGE)>.*?</(?:ADDITIONAL_METADATA|USER_SETTINGS_CHANGE)>",
    re.DOTALL,
)


def plugin_root() -> str:
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_config(root: Optional[str] = None) -> Dict[str, Any]:
    cfg: Dict[str, Any] = {
        "threshold_percent": DEFAULT_CONFIG["threshold_percent"],
        "rewarn_bands": list(DEFAULT_CONFIG["rewarn_bands"]),
        "default_context_window": DEFAULT_CONFIG["default_context_window"],
        "model_windows": dict(DEFAULT_CONFIG["model_windows"]),
    }
    base = root or plugin_root()
    cfg_path = os.path.join(base, "config.json")
    try:
        with open(cfg_path, "r", encoding="utf-8") as f:
            raw = json.load(f)
        if isinstance(raw, dict):
            if "threshold_percent" in raw:
                cfg["threshold_percent"] = float(raw["threshold_percent"])
            if isinstance(raw.get("rewarn_bands"), list) and raw["rewarn_bands"]:
                cfg["rewarn_bands"] = [float(x) for x in raw["rewarn_bands"]]
            if "default_context_window" in raw:
                cfg["default_context_window"] = int(raw["default_context_window"])
            if isinstance(raw.get("model_windows"), dict):
                merged = dict(cfg["model_windows"])
                for k, v in raw["model_windows"].items():
                    try:
                        merged[str(k)] = int(v)
                    except (TypeError, ValueError):
                        pass
                cfg["model_windows"] = merged
    except Exception:
        pass

    env_thresh = os.environ.get("REINCARNATE_THRESHOLD", "").strip()
    if env_thresh:
        try:
            cfg["threshold_percent"] = float(env_thresh.rstrip("%"))
        except ValueError:
            pass

    return cfg


def normalize_model_name(model_name: str) -> str:
    return re.sub(r"[\s_]+", "-", (model_name or "").strip().lower())


def resolve_context_window(model_name: str, cfg: Dict[str, Any]) -> int:
    env_win = os.environ.get("REINCARNATE_CONTEXT_WINDOW", "").strip()
    if env_win:
        try:
            val = int(env_win)
            if val > 0:
                return val
        except ValueError:
            pass

    norm = normalize_model_name(model_name)
    windows = cfg.get("model_windows") or {}
    if norm:
        for key in sorted(windows.keys(), key=len, reverse=True):
            norm_key = normalize_model_name(key)
            if norm_key and norm_key in norm:
                val = int(windows[key])
                if val > 0:
                    return val

    default_win = int(cfg.get("default_context_window") or 1048576)
    return default_win if default_win > 0 else 1048576


def format_tokens(count: int) -> str:
    if count >= 1_000_000:
        return f"{count / 1_000_000:.2f}M"
    if count >= 1_000:
        return f"{count / 1_000:.1f}k"
    return str(count)


def extract_user_text(content: str, max_len: int = 100) -> str:
    if not content:
        return ""
    m = USER_REQUEST_RE.search(content)
    text = m.group(1) if m else METADATA_STRIP_RE.sub("", content)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > max_len:
        return text[: max_len - 1].rstrip() + "…"
    return text


def _unquote_arg(value: Any) -> str:
    if isinstance(value, str):
        s = value.strip()
        if len(s) >= 2 and s[0] == '"' and s[-1] == '"':
            try:
                decoded = json.loads(s)
                if isinstance(decoded, str):
                    return decoded
            except Exception:
                pass
        return s
    return ""


def _extract_edit_paths(tool_calls: Any) -> Tuple[List[str], int]:
    """Return (edited_file_paths, run_command_count) for a PLANNER_RESPONSE."""
    edited: List[str] = []
    cmd_count = 0
    if not isinstance(tool_calls, list):
        return edited, cmd_count

    for tc in tool_calls:
        if not isinstance(tc, dict):
            continue
        name = str(tc.get("name") or "").strip().lower()
        if name == "run_command":
            cmd_count += 1
        elif name in EDIT_TOOL_NAMES:
            args = tc.get("args") or {}
            path_val = ""
            if isinstance(args, dict):
                for key in ("Path", "path", "TargetFile", "target_file", "FilePath", "file_path"):
                    if key in args:
                        path_val = _unquote_arg(args[key])
                        if path_val:
                            break
            edited.append(path_val or f"<{name}>")
    return edited, cmd_count


def parse_transcript(
    transcript_path: str,
    fallback_model: str = "",
    cfg: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Parse transcript.jsonl into turn timeline, token stats, and guard markers."""
    config = cfg or load_config()
    threshold = float(config.get("threshold_percent", 50))
    path = os.path.expanduser(transcript_path)

    turns: List[Dict[str, Any]] = []
    compactions: List[Dict[str, Any]] = []
    warned_bands_since_reset: Set[float] = set()

    latest_tokens = 0
    latest_output_tokens = 0
    latest_model = ""
    prev_tokens = 0
    current_turn: Optional[Dict[str, Any]] = None
    total_steps = 0

    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for line_no, raw_line in enumerate(f, start=1):
            raw_line = raw_line.strip()
            if not raw_line:
                continue
            try:
                entry = json.loads(raw_line)
            except json.JSONDecodeError:
                continue
            if not isinstance(entry, dict):
                continue

            total_steps += 1
            step_index = entry.get("step_index", line_no - 1)
            entry_type = str(entry.get("type") or "")
            entry_type_upper = entry_type.upper()
            source = str(entry.get("source") or "").upper()
            created_at = str(entry.get("created_at") or "")

            if "COMPACT" in entry_type_upper or "CHECKPOINT" in entry_type_upper:
                compactions.append(
                    {
                        "step_index": step_index,
                        "turn_index": len(turns),
                        "created_at": created_at,
                        "reason": entry_type,
                    }
                )
                warned_bands_since_reset.clear()

            if entry_type_upper == "USER_INPUT" and source in ("", "USER_EXPLICIT"):
                current_turn = {
                    "turn_number": len(turns) + 1,
                    "step_index": step_index,
                    "created_at": created_at,
                    "preview": extract_user_text(str(entry.get("content") or "")),
                    "enter_tokens": None,
                    "end_tokens": None,
                    "model": "",
                    "edited_files": [],
                    "run_command_count": 0,
                    "compacted_in_turn": False,
                }
                turns.append(current_turn)
                continue

            if entry_type_upper == "SYSTEM_MESSAGE":
                content = str(entry.get("content") or "")
                for match in GUARD_MARKER_RE.finditer(content):
                    try:
                        warned_bands_since_reset.add(float(match.group(1)))
                    except ValueError:
                        pass
                continue

            if entry_type_upper == "PLANNER_RESPONSE":
                in_tok = int(entry.get("input_tokens") or 0)
                cache_tok = int(entry.get("cache_read_tokens") or 0)
                out_tok = int(entry.get("output_tokens") or 0)
                prompt_tok = in_tok + cache_tok
                model = str(entry.get("model") or "").strip()

                if model:
                    latest_model = model

                if prompt_tok > 0:
                    if (
                        prev_tokens > 0
                        and prompt_tok <= prev_tokens * 0.72
                        and (prev_tokens - prompt_tok) >= 20000
                    ):
                        compactions.append(
                            {
                                "step_index": step_index,
                                "turn_index": len(turns),
                                "created_at": created_at,
                                "reason": f"token_drop ({format_tokens(prev_tokens)} -> {format_tokens(prompt_tok)})",
                            }
                        )
                        if current_turn is not None:
                            current_turn["compacted_in_turn"] = True
                        warned_bands_since_reset.clear()

                    eff_model = model or latest_model or fallback_model
                    win_at_step = resolve_context_window(eff_model, config)
                    pct_at_step = (prompt_tok / float(win_at_step)) * 100.0
                    if pct_at_step < threshold:
                        warned_bands_since_reset.clear()

                    latest_tokens = prompt_tok
                    latest_output_tokens = out_tok
                    prev_tokens = prompt_tok

                    if current_turn is not None:
                        if current_turn["enter_tokens"] is None:
                            current_turn["enter_tokens"] = prompt_tok
                        current_turn["end_tokens"] = prompt_tok
                        if model:
                            current_turn["model"] = model

                edited, cmds = _extract_edit_paths(entry.get("tool_calls"))
                if current_turn is not None:
                    for p in edited:
                        if p not in current_turn["edited_files"]:
                            current_turn["edited_files"].append(p)
                    current_turn["run_command_count"] += cmds

    effective_model = latest_model or fallback_model or "unknown"
    context_window = resolve_context_window(effective_model, config)
    used_percent = (latest_tokens / float(context_window)) * 100.0 if latest_tokens > 0 else 0.0

    latest_compaction_turn = compactions[-1]["turn_index"] if compactions else 0
    for idx, turn in enumerate(turns):
        enter_tok = turn["enter_tokens"]
        if enter_tok is None:
            turn["enter_percent"] = None
            turn["delta_tokens"] = None
        else:
            turn["enter_percent"] = (enter_tok / float(context_window)) * 100.0
            next_tok = None
            for later_turn in turns[idx + 1 :]:
                if later_turn["enter_tokens"] is not None:
                    next_tok = later_turn["enter_tokens"]
                    break
            if next_tok is None:
                next_tok = latest_tokens
            turn["delta_tokens"] = (next_tok - enter_tok) if next_tok is not None else None

        cum_edits: List[str] = []
        cum_cmds = 0
        for later in turns[idx:]:
            for p in later["edited_files"]:
                if p not in cum_edits:
                    cum_edits.append(p)
            cum_cmds += later["run_command_count"]
        turn["edits_from_here_onward"] = cum_edits
        turn["cmds_from_here_onward"] = cum_cmds
        turn["after_latest_compaction"] = turn["turn_number"] > latest_compaction_turn

    return {
        "transcript_path": path,
        "total_steps": total_steps,
        "model": effective_model,
        "context_window": context_window,
        "latest_tokens": latest_tokens,
        "latest_output_tokens": latest_output_tokens,
        "used_percent": used_percent,
        "threshold_percent": threshold,
        "turns": turns,
        "compactions": compactions,
        "warned_bands_since_reset": sorted(warned_bands_since_reset),
    }


def auto_find_transcript() -> Optional[str]:
    app_data = os.environ.get("ANTIGRAVITY_APP_DATA_DIR", "").strip()
    conv_id = os.environ.get("ANTIGRAVITY_CONVERSATION_ID", "").strip()
    if app_data and conv_id:
        candidate = os.path.join(
            os.path.expanduser(app_data),
            "brain",
            conv_id,
            ".system_generated",
            "logs",
            "transcript.jsonl",
        )
        if os.path.isfile(candidate):
            return candidate
    return None
