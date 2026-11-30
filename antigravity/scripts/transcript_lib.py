#!/usr/bin/env python3
"""Shared utilities for parsing Antigravity CLI transcript.jsonl logs (v2.0).

Key capabilities:
- Append-only branch reconstruction: Antigravity CLI does NOT truncate
  transcript.jsonl on rewind; instead, step_index rolls back to the rewind
  point. This module reconstructs the exact active branch AND preserves
  abandoned branches so handoff prompts can be recovered automatically without
  copy-paste or temporary files.
- Untruncated recovery: when transcript.jsonl truncates a handoff entry, loads
  the exact verbatim content from sibling transcript_full.jsonl.
- Fast tail peek: O(1) tail scan so PreInvocation hooks return in milliseconds
  when context usage is below threshold.
- Conservative multi-model window calculation and strict USER_EXPLICIT turn
  filtering (excludes subagents).

Zero external dependencies; compatible with Python 3.9+.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from typing import Any, Dict, List, Optional, Set, Tuple

DEFAULT_CONFIG: Dict[str, Any] = {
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

REINCARNATE_CMD_RE = re.compile(
    r"^/reincarnate(?::reincarnate)?(?:\s|$)", re.IGNORECASE
)
COMPACT_CMD_RE = re.compile(r"^/compact(?:\s|$)", re.IGNORECASE)
HANDOFF_HEADER_RE = re.compile(r"\[reincarnate(?:\s*[·\-\|:]|\])", re.IGNORECASE)
HANDOFF_ID_RE = re.compile(r"\bid=([a-zA-Z0-9_-]{4,32})")
HANDOFF_TURNS_RE = re.compile(r"Turn\s*#?(\d+)\s*(?:→|->)\s*#?(\d+)", re.IGNORECASE)
LANDED_MARKER_RE = re.compile(r"\[reincarnate-landed\s+id=([a-zA-Z0-9_-]{4,32})")
CONTEXT_NOTE_MARKER = "[reincarnate-note]"
FENCED_REINCARNATE_RE = re.compile(
    r"(`{3,})reincarnate[ \t]*\r?\n(.*?)\r?\n\1(?=[ \t]*(?:\r?\n|$))",
    re.DOTALL | re.IGNORECASE,
)
ANY_FENCED_BLOCK_RE = re.compile(
    r"(`{3,})[a-zA-Z0-9_-]*[ \t]*\r?\n(.*?)\r?\n\1(?=[ \t]*(?:\r?\n|$))",
    re.DOTALL,
)
USER_REQUEST_RE = re.compile(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", re.DOTALL)
METADATA_STRIP_RE = re.compile(
    r"<(?:ADDITIONAL_METADATA|USER_SETTINGS_CHANGE)>.*?</(?:ADDITIONAL_METADATA|USER_SETTINGS_CHANGE)>",
    re.DOTALL,
)


def plugin_root() -> str:
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_config(root: Optional[str] = None) -> Dict[str, Any]:
    cfg: Dict[str, Any] = {
        "threshold_percent": float(DEFAULT_CONFIG["threshold_percent"]),
        "max_tokens_threshold": int(DEFAULT_CONFIG["max_tokens_threshold"]),
        "min_reclaim_tokens": int(DEFAULT_CONFIG["min_reclaim_tokens"]),
        "min_reclaim_current_percent": float(
            DEFAULT_CONFIG["min_reclaim_current_percent"]
        ),
        "default_context_window": int(DEFAULT_CONFIG["default_context_window"]),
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
            if "max_tokens_threshold" in raw:
                cfg["max_tokens_threshold"] = int(raw["max_tokens_threshold"])
            if "min_reclaim_tokens" in raw:
                cfg["min_reclaim_tokens"] = int(raw["min_reclaim_tokens"])
            if "min_reclaim_current_percent" in raw:
                cfg["min_reclaim_current_percent"] = float(
                    raw["min_reclaim_current_percent"]
                )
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

    env_max_tok = os.environ.get("REINCARNATE_MAX_TOKENS", "").strip()
    if env_max_tok:
        try:
            cfg["max_tokens_threshold"] = max(0, int(env_max_tok))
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


def effective_token_threshold(context_window: int, cfg: Dict[str, Any]) -> int:
    pct = float(cfg.get("threshold_percent", 35))
    pct_tokens = int(context_window * (pct / 100.0))
    cap = int(cfg.get("max_tokens_threshold") or 0)
    if cap > 0 and pct_tokens > 0:
        return min(pct_tokens, cap)
    return max(pct_tokens, cap)


def is_above_threshold(tokens: int, context_window: int, cfg: Dict[str, Any]) -> bool:
    if tokens <= 0 or context_window <= 0:
        return False
    return tokens >= effective_token_threshold(context_window, cfg)


def format_tokens(count: int) -> str:
    if count >= 1_000_000:
        return f"{count / 1_000_000:.2f}M"
    if count >= 1_000:
        return f"{count / 1_000:.1f}k"
    return str(count)


def extract_user_raw_text(content: str) -> str:
    if not content:
        return ""
    m = USER_REQUEST_RE.search(content)
    text = m.group(1) if m else METADATA_STRIP_RE.sub("", content)
    return text.strip()


def normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip()


def extract_user_text(content: str, max_len: int = 100) -> str:
    text = normalize_ws(extract_user_raw_text(content))
    if len(text) > max_len:
        return text[: max_len - 1].rstrip() + "…"
    return text


def is_reincarnate_command(text: str) -> bool:
    return bool(REINCARNATE_CMD_RE.match((text or "").strip()))


def is_compact_command(text: str) -> bool:
    return bool(COMPACT_CMD_RE.match((text or "").strip()))


def contains_handoff_header(text: str, max_lines: int = 6) -> bool:
    """Check the first few non-empty lines for a [reincarnate ...] header."""
    if not text:
        return False
    raw = extract_user_raw_text(text)
    checked = 0
    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if HANDOFF_HEADER_RE.search(stripped):
            return True
        checked += 1
        if checked >= max_lines:
            break
    return False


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


def _extract_tool_actions(tool_calls: Any) -> Tuple[List[str], List[str]]:
    """Return (edited_file_paths, run_commands) for a PLANNER_RESPONSE."""
    edited: List[str] = []
    cmds: List[str] = []
    if not isinstance(tool_calls, list):
        return edited, cmds

    for tc in tool_calls:
        if not isinstance(tc, dict):
            continue
        name = str(tc.get("name") or "").strip().lower()
        args = tc.get("args") or {}
        if name == "run_command":
            cmd_val = ""
            if isinstance(args, dict):
                for key in ("CommandLine", "command_line", "command", "cmd"):
                    if key in args:
                        cmd_val = _unquote_arg(args[key])
                        if cmd_val:
                            break
            summary = re.sub(r"\s+", " ", cmd_val).strip()
            if len(summary) > 90:
                summary = summary[:89].rstrip() + "…"
            cmds.append(summary or "<run_command>")
        elif name in EDIT_TOOL_NAMES:
            path_val = ""
            if isinstance(args, dict):
                for key in (
                    "Path",
                    "path",
                    "TargetFile",
                    "target_file",
                    "FilePath",
                    "file_path",
                ):
                    if key in args:
                        path_val = _unquote_arg(args[key])
                        if path_val:
                            break
            edited.append(path_val or f"<{name}>")
    return edited, cmds


def fast_tail_peek(transcript_path: str, tail_bytes: int = 262144) -> Dict[str, Any]:
    """Quickly read the tail of transcript.jsonl for latest token usage & step_index.

    Runs in O(1) I/O regardless of total transcript size so PreInvocation hooks
    exit in milliseconds when context usage is below threshold.
    """
    path = os.path.expanduser(transcript_path)
    result: Dict[str, Any] = {
        "latest_tokens": 0,
        "latest_model": "",
        "last_step_index": None,
        "last_entry_type": "",
    }
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            if size > tail_bytes:
                f.seek(size - tail_bytes)
                # Discard potentially partial first line.
                f.readline()
            chunk = f.read().decode("utf-8", errors="replace")
    except Exception:
        return result

    lines = [ln.strip() for ln in chunk.splitlines() if ln.strip()]
    for raw_line in reversed(lines):
        try:
            entry = json.loads(raw_line)
        except json.JSONDecodeError:
            continue
        if not isinstance(entry, dict):
            continue
        si = entry.get("step_index")
        et = str(entry.get("type") or "").upper()
        if result["last_step_index"] is None and isinstance(si, int):
            result["last_step_index"] = si
            result["last_entry_type"] = et
        if et == "PLANNER_RESPONSE" and result["latest_tokens"] == 0:
            in_tok = int(entry.get("input_tokens") or 0)
            cache_tok = int(entry.get("cache_read_tokens") or 0)
            prompt_tok = in_tok + cache_tok
            model = str(entry.get("model") or "").strip()
            if prompt_tok > 0:
                result["latest_tokens"] = prompt_tok
                result["latest_model"] = model
                break
    return result


def _load_records_with_branches(
    transcript_path: str,
    virtual_rewind_step: Optional[int] = None,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Read transcript.jsonl and split into (active_records, abandoned_branches).

    Each record is {"line_no": int, "step_index": int, "entry": dict}.
    Antigravity CLI appends to transcript.jsonl on rewind, resetting step_index
    back to the rewind point. Whenever step_index <= previous active step_index,
    all active records with step_index >= new step_index are moved into
    abandoned_branches.

    If virtual_rewind_step is supplied (e.g. from PreInvocation initialNumSteps
    before the post-rewind USER_INPUT is flushed to disk) and is strictly less
    than the tail step_index + 1, trailing active records with
    step_index >= virtual_rewind_step are also staged as the latest abandoned
    branch.
    """
    path = os.path.expanduser(transcript_path)
    active: List[Dict[str, Any]] = []
    abandoned: List[Dict[str, Any]] = []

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

            si = entry.get("step_index")
            if not isinstance(si, int):
                si = (active[-1]["step_index"] + 1) if active else 0

            if active and si <= active[-1]["step_index"]:
                popped: List[Dict[str, Any]] = []
                while active and active[-1]["step_index"] >= si:
                    popped.append(active.pop())
                popped.reverse()
                if popped:
                    abandoned.append(
                        {
                            "split_step_index": si,
                            "abandoned_at_line": line_no,
                            "records": popped,
                        }
                    )

            active.append({"line_no": line_no, "step_index": si, "entry": entry})

    if (
        virtual_rewind_step is not None
        and active
        and virtual_rewind_step <= active[-1]["step_index"]
    ):
        popped = []
        while active and active[-1]["step_index"] >= virtual_rewind_step:
            popped.append(active.pop())
        popped.reverse()
        if popped:
            abandoned.append(
                {
                    "split_step_index": virtual_rewind_step,
                    "abandoned_at_line": (
                        popped[-1]["line_no"] + 1 if popped else 1
                    ),
                    "records": popped,
                    "virtual": True,
                }
            )

    return active, abandoned


def _read_full_entry_content(
    transcript_path: str,
    line_no: int,
    step_index: int,
    created_at: str,
    fallback_content: str,
) -> str:
    """Resolve full untruncated content from sibling transcript_full.jsonl."""
    base_dir = os.path.dirname(os.path.expanduser(transcript_path))
    full_path = os.path.join(base_dir, "transcript_full.jsonl")
    if not os.path.isfile(full_path):
        return fallback_content

    try:
        # First try exact 1-based line_no match (fast & standard 1:1 alignment).
        exact_candidate: Optional[Dict[str, Any]] = None
        fallback_matches: List[Dict[str, Any]] = []
        with open(full_path, "r", encoding="utf-8", errors="replace") as f:
            for idx, raw_line in enumerate(f, start=1):
                if idx == line_no:
                    try:
                        obj = json.loads(raw_line)
                        if (
                            isinstance(obj, dict)
                            and obj.get("step_index") == step_index
                            and str(obj.get("type") or "").upper() == "PLANNER_RESPONSE"
                        ):
                            exact_candidate = obj
                            break
                    except json.JSONDecodeError:
                        pass
                # Also collect step_index + created_at matches in case line offsets drifted.
                if created_at and created_at in raw_line:
                    try:
                        obj = json.loads(raw_line)
                        if (
                            isinstance(obj, dict)
                            and obj.get("step_index") == step_index
                            and str(obj.get("type") or "").upper() == "PLANNER_RESPONSE"
                            and str(obj.get("created_at") or "") == created_at
                        ):
                            fallback_matches.append(obj)
                    except json.JSONDecodeError:
                        pass
        chosen = exact_candidate or (fallback_matches[-1] if fallback_matches else None)
        if chosen and isinstance(chosen.get("content"), str) and chosen["content"]:
            return chosen["content"]
    except Exception:
        pass
    return fallback_content


def extract_handoff_from_text(text: str) -> Optional[Dict[str, Any]]:
    """Extract a reincarnate handoff block from a PLANNER_RESPONSE text.

    Priority:
    1. Last ```reincarnate fenced code block.
    2. Last generic fenced block whose first 3 non-empty lines contain a
       [reincarnate ...] header (ignoring SKILL.md template docs).
    3. Raw un-fenced reply whose first 5 non-empty lines start a [reincarnate ...]
       handoff (backward-compatible with v1.0 outputs).
    """
    if not text or "[reincarnate" not in text.lower():
        return None

    candidate_body: Optional[str] = None

    # 1. Explicit ```reincarnate fence
    matches = list(FENCED_REINCARNATE_RE.finditer(text))
    for m in reversed(matches):
        body = m.group(2).strip()
        if body and "*(Note: The outer markdown fence" not in body:
            candidate_body = body
            break

    # 2. Generic fenced block containing [reincarnate ...] near the top
    if candidate_body is None:
        for m in reversed(list(ANY_FENCED_BLOCK_RE.finditer(text))):
            body = m.group(2).strip()
            if not body or "*(Note: The outer markdown fence" in body:
                continue
            if contains_handoff_header(body, max_lines=3) and "\n### " in body:
                candidate_body = body
                break

    # 3. Raw un-fenced v1.0-style handoff
    if candidate_body is None and "*(Note: The outer markdown fence" not in text:
        lines = text.splitlines()
        non_empty_seen = 0
        for idx, ln in enumerate(lines):
            stripped = ln.strip()
            if not stripped:
                continue
            if HANDOFF_HEADER_RE.search(stripped):
                body = "\n".join(lines[idx:]).strip()
                if "\n### " in body:
                    candidate_body = body
                break
            non_empty_seen += 1
            if non_empty_seen >= 5:
                break

    if not candidate_body:
        return None

    first_line = ""
    for ln in candidate_body.splitlines():
        if ln.strip():
            first_line = ln.strip()
            break

    id_match = HANDOFF_ID_RE.search(first_line)
    handoff_id = (
        id_match.group(1)
        if id_match
        else hashlib.sha256(candidate_body.encode("utf-8")).hexdigest()[:8]
    )

    from_turn: Optional[int] = None
    target_turn: Optional[int] = None
    turns_match = HANDOFF_TURNS_RE.search(first_line)
    if turns_match:
        try:
            from_turn = int(turns_match.group(1))
            target_turn = int(turns_match.group(2))
        except ValueError:
            pass

    return {
        "id": handoff_id,
        "header": first_line,
        "from_turn": from_turn,
        "target_turn": target_turn,
        "body": candidate_body,
    }


def find_abandoned_handoff(
    transcript_path: str,
    abandoned_branches: List[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    """Search the most recent abandoned branch for a reincarnate handoff."""
    if not abandoned_branches:
        return None

    latest_branch = abandoned_branches[-1]
    records = latest_branch.get("records") or []
    for rec in reversed(records):
        entry = rec["entry"]
        if str(entry.get("type") or "").upper() != "PLANNER_RESPONSE":
            continue
        content = str(entry.get("content") or "")
        if "[reincarnate" not in content.lower():
            continue
        truncated = entry.get("truncated_fields") or []
        if "content" in truncated:
            content = _read_full_entry_content(
                transcript_path=transcript_path,
                line_no=rec["line_no"],
                step_index=rec["step_index"],
                created_at=str(entry.get("created_at") or ""),
                fallback_content=content,
            )
        parsed = extract_handoff_from_text(content)
        if parsed is not None:
            parsed["split_step_index"] = latest_branch["split_step_index"]
            parsed["source_step_index"] = rec["step_index"]
            parsed["source_line_no"] = rec["line_no"]
            parsed["created_at"] = str(entry.get("created_at") or "")
            parsed["virtual_branch"] = bool(latest_branch.get("virtual"))
            return parsed
    return None


def suggest_candidates(
    state: Dict[str, Any], cfg: Optional[Dict[str, Any]] = None
) -> List[Dict[str, Any]]:
    """Suggest active turns (including current turn) that reclaim meaningful context.

    Reclaim bar: >= max(min_reclaim_tokens, current_tokens * min_reclaim_current_percent%).
    """
    config = cfg or load_config()
    latest = int(state["latest_tokens"])
    win = int(state["context_window"])
    turns = state["turns"]
    if latest <= 0 or win <= 0 or not turns:
        return []

    min_tok = int(config.get("min_reclaim_tokens", 30000))
    min_cur_pct = float(config.get("min_reclaim_current_percent", 25))
    min_reclaim = max(min_tok, int(latest * (min_cur_pct / 100.0)))

    candidates: List[Dict[str, Any]] = []
    for turn in turns:
        if not turn.get("after_latest_compaction", True):
            continue
        enter_tok = turn.get("enter_tokens")
        if enter_tok is None or enter_tok >= latest:
            continue
        reclaim_tok = latest - int(enter_tok)
        if reclaim_tok < min_reclaim:
            continue
        reclaim_pct = (reclaim_tok / float(win)) * 100.0
        candidates.append(
            {
                "turn_number": turn["turn_number"],
                "step_index": turn["step_index"],
                "created_at": turn["created_at"],
                "enter_tokens": enter_tok,
                "enter_percent": turn["enter_percent"],
                "reclaim_tokens": reclaim_tok,
                "reclaim_percent": reclaim_pct,
                "is_current_turn": turn["turn_number"] == turns[-1]["turn_number"],
                "edits_from_here_onward": turn["edits_from_here_onward"],
                "cmds_from_here_onward": turn["cmds_from_here_onward"],
                "preview": turn["preview"],
            }
        )
    return candidates


def compute_handoff_id(state: Dict[str, Any]) -> str:
    seed = (
        f"{state.get('transcript_path', '')}|"
        f"{state.get('last_active_step_index', 0)}|"
        f"{state.get('latest_tokens', 0)}|"
        f"{len(state.get('turns') or [])}"
    )
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:8]


def parse_transcript(
    transcript_path: str,
    fallback_model: str = "",
    cfg: Optional[Dict[str, Any]] = None,
    virtual_rewind_step: Optional[int] = None,
) -> Dict[str, Any]:
    """Parse transcript.jsonl active branch + abandoned branches."""
    config = cfg or load_config()
    path = os.path.expanduser(transcript_path)
    active_records, abandoned_branches = _load_records_with_branches(
        path, virtual_rewind_step=virtual_rewind_step
    )

    turns: List[Dict[str, Any]] = []
    compactions: List[Dict[str, Any]] = []
    landed_handoff_ids: Set[str] = set()
    active_models: Set[str] = set()

    latest_tokens = 0
    latest_output_tokens = 0
    latest_model = ""
    prev_tokens = 0
    prev_model = ""
    current_turn: Optional[Dict[str, Any]] = None

    has_planner_after_last_user = False
    has_note_after_last_user = False

    for rec in active_records:
        entry = rec["entry"]
        step_index = rec["step_index"]
        entry_type = str(entry.get("type") or "")
        entry_type_upper = entry_type.upper()
        source = str(entry.get("source") or "").upper()
        created_at = str(entry.get("created_at") or "")
        content = str(entry.get("content") or "")

        # Track landed handoff IDs anywhere on the active branch.
        if content:
            for m in LANDED_MARKER_RE.finditer(content):
                landed_handoff_ids.add(m.group(1))

        # Explicit compaction event (avoid broad "CHECKPOINT" substring false positives).
        if "COMPACT" in entry_type_upper:
            compactions.append(
                {
                    "step_index": step_index,
                    "turn_index": len(turns),
                    "created_at": created_at,
                    "reason": entry_type,
                }
            )
            active_models.clear()

        # Strict USER_EXPLICIT check excludes internal/subagent prompts with empty source.
        if entry_type_upper == "USER_INPUT" and source == "USER_EXPLICIT":
            raw_user = extract_user_raw_text(content)
            current_turn = {
                "turn_number": len(turns) + 1,
                "step_index": step_index,
                "created_at": created_at,
                "preview": extract_user_text(content),
                "raw_text": raw_user,
                "is_reincarnate_cmd": is_reincarnate_command(raw_user),
                "enter_tokens": None,
                "end_tokens": None,
                "model": "",
                "edited_files": [],
                "run_commands": [],
                "run_command_count": 0,
                "compacted_in_turn": False,
            }
            turns.append(current_turn)
            has_planner_after_last_user = False
            has_note_after_last_user = False
            continue

        if entry_type_upper == "SYSTEM_MESSAGE":
            if CONTEXT_NOTE_MARKER in content:
                has_note_after_last_user = True
            continue

        if entry_type_upper == "PLANNER_RESPONSE":
            if current_turn is not None:
                has_planner_after_last_user = True

            in_tok = int(entry.get("input_tokens") or 0)
            cache_tok = int(entry.get("cache_read_tokens") or 0)
            out_tok = int(entry.get("output_tokens") or 0)
            prompt_tok = in_tok + cache_tok
            model = str(entry.get("model") or "").strip()

            if model:
                latest_model = model
                active_models.add(model)

            if prompt_tok > 0:
                # Strict heuristic compaction check: same model + large sharp drop (>45% & >=40k).
                same_model = (
                    not prev_model
                    or not model
                    or normalize_model_name(model) == normalize_model_name(prev_model)
                )
                if (
                    same_model
                    and prev_tokens >= 80000
                    and prompt_tok <= prev_tokens * 0.55
                    and (prev_tokens - prompt_tok) >= 40000
                ):
                    compactions.append(
                        {
                            "step_index": step_index,
                            "turn_index": len(turns),
                            "created_at": created_at,
                            "reason": (
                                f"token_drop ({format_tokens(prev_tokens)} -> "
                                f"{format_tokens(prompt_tok)})"
                            ),
                        }
                    )
                    if current_turn is not None:
                        current_turn["compacted_in_turn"] = True
                    active_models.clear()
                    if model:
                        active_models.add(model)

                latest_tokens = prompt_tok
                latest_output_tokens = out_tok
                prev_tokens = prompt_tok
                if model:
                    prev_model = model

                if current_turn is not None:
                    if current_turn["enter_tokens"] is None:
                        current_turn["enter_tokens"] = prompt_tok
                    current_turn["end_tokens"] = prompt_tok
                    if model:
                        current_turn["model"] = model

            edited, cmds = _extract_tool_actions(entry.get("tool_calls"))
            if current_turn is not None:
                for p in edited:
                    if p not in current_turn["edited_files"]:
                        current_turn["edited_files"].append(p)
                current_turn["run_commands"].extend(cmds)
                current_turn["run_command_count"] += len(cmds)

    effective_model = latest_model or fallback_model or "unknown"

    # Conservative window across active models (prevents Orchestrator dual-model oscillation).
    candidate_windows: List[int] = []
    for m in active_models:
        candidate_windows.append(resolve_context_window(m, config))
    if not candidate_windows:
        candidate_windows.append(resolve_context_window(effective_model, config))
    context_window = min(candidate_windows)

    used_percent = (
        (latest_tokens / float(context_window)) * 100.0 if latest_tokens > 0 else 0.0
    )
    eff_thresh_tokens = effective_token_threshold(context_window, config)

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
            turn["delta_tokens"] = (
                (next_tok - enter_tok) if next_tok is not None else None
            )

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

    latest_abandoned_handoff = find_abandoned_handoff(path, abandoned_branches)

    # Determine how many non-/reincarnate user turns occurred at/after the latest rewind split.
    turns_since_latest_rewind: Optional[int] = None
    non_cmd_turns_since_rewind = 0
    latest_split_step: Optional[int] = (
        abandoned_branches[-1]["split_step_index"] if abandoned_branches else None
    )
    if latest_split_step is not None:
        turns_at_or_after = [
            t for t in turns if t["step_index"] >= latest_split_step
        ]
        turns_since_latest_rewind = len(turns_at_or_after)
        non_cmd_turns_since_rewind = sum(
            1 for t in turns_at_or_after if not t["is_reincarnate_cmd"]
        )

    last_active_step = active_records[-1]["step_index"] if active_records else -1
    last_active_entry = active_records[-1]["entry"] if active_records else {}
    last_active_type = str(last_active_entry.get("type") or "").upper()
    last_active_is_reincarnate_note = (
        last_active_type == "SYSTEM_MESSAGE"
        and CONTEXT_NOTE_MARKER in str(last_active_entry.get("content") or "")
    )
    last_active_is_final_planner = last_active_type == "PLANNER_RESPONSE" and not bool(
        last_active_entry.get("tool_calls")
    )

    state: Dict[str, Any] = {
        "transcript_path": path,
        "active_steps": len(active_records),
        "last_active_step_index": last_active_step,
        "abandoned_branch_count": len(abandoned_branches),
        "model": effective_model,
        "active_models": sorted(active_models),
        "context_window": context_window,
        "latest_tokens": latest_tokens,
        "latest_output_tokens": latest_output_tokens,
        "used_percent": used_percent,
        "threshold_percent": float(config.get("threshold_percent", 35)),
        "max_tokens_threshold": int(config.get("max_tokens_threshold", 200000)),
        "effective_threshold_tokens": eff_thresh_tokens,
        "above_threshold": is_above_threshold(latest_tokens, context_window, config),
        "turns": turns,
        "compactions": compactions,
        "has_planner_after_last_user": has_planner_after_last_user,
        "has_note_after_last_user": has_note_after_last_user,
        "last_active_is_reincarnate_note": last_active_is_reincarnate_note,
        "last_active_is_final_planner": last_active_is_final_planner,
        "landed_handoff_ids": sorted(landed_handoff_ids),
        "latest_split_step_index": latest_split_step,
        "turns_since_latest_rewind": turns_since_latest_rewind,
        "non_cmd_turns_since_rewind": non_cmd_turns_since_rewind,
        "latest_abandoned_handoff": latest_abandoned_handoff,
    }
    state["candidates"] = suggest_candidates(state, config)
    state["suggested_handoff_id"] = compute_handoff_id(state)
    return state


def evaluate_handoff_autoload(
    state: Dict[str, Any],
    incoming_is_reincarnate_cmd: bool = True,
) -> Dict[str, Any]:
    """Decide whether an abandoned handoff should be auto-loaded right now.

    Returns {"action": "load" | "stale" | "none", "handoff": ..., "reason": ...}.
    """
    handoff = state.get("latest_abandoned_handoff")
    if not handoff:
        return {"action": "none", "handoff": None, "reason": "no_abandoned_handoff"}

    hid = handoff["id"]
    if hid in set(state.get("landed_handoff_ids") or []):
        return {"action": "none", "handoff": handoff, "reason": "already_landed"}

    if not incoming_is_reincarnate_cmd:
        return {"action": "none", "handoff": handoff, "reason": "not_reincarnate_cmd"}

    turns = state.get("turns") or []
    if handoff.get("virtual_branch"):
        actual_turn = len(turns) + 1
    else:
        actual_turn = turns[-1]["turn_number"] if turns else 1

    non_cmd = int(state.get("non_cmd_turns_since_rewind") or 0)
    if non_cmd > 0:
        return {
            "action": "stale",
            "handoff": handoff,
            "actual_turn": actual_turn,
            "reason": f"{non_cmd}_user_turn(s)_sent_after_rewind",
        }

    return {
        "action": "load",
        "handoff": handoff,
        "actual_turn": actual_turn,
        "reason": "fresh_rewind_ready",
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
