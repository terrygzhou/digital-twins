"""`codex` source: codex CLI session store (<dir>/YYYY/MM/DD/rollout-*.jsonl)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from .base import Capability, IngestItem, Source
from .session import build_content, to_iso

CAPABILITY = Capability(
    runtime="codex-session-store", credential=None, prefix="codex:")

_MAX_CHARS = 8000


def _parse_ts(value) -> datetime | None:
    """ISO-8601 string -> aware UTC datetime (None if unparseable)."""
    if value is None:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def _extract_codex_text(content) -> str:
    """Extract text from codex content parts (input_text / output_text)."""
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts = []
        for part in content:
            if isinstance(part, dict):
                t = part.get("type", "")
                if t in ("input_text", "output_text", "text"):
                    txt = (part.get("text") or "").strip()
                    if txt:
                        parts.append(txt)
        return "\n".join(parts)
    return ""


def _flatten_codex(path: Path) -> dict:
    """One codex rollout JSONL -> {session_id, cwd, started, messages: [(role, text, ts)]}."""
    sid = None
    cwd = None
    started = None
    messages: list[tuple[str, str, datetime | None]] = []
    last_ts: datetime | None = None

    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                o = json.loads(line)
            except json.JSONDecodeError:
                continue

            ts = _parse_ts(o.get("timestamp"))
            t = o.get("type")
            payload = o.get("payload") or {}

            if t == "session_meta":
                sid = payload.get("id") or payload.get("session_id")
                cwd = payload.get("cwd")
                started = _parse_ts(payload.get("timestamp"))
            elif t == "response_item":
                role = payload.get("role")
                msg_type = payload.get("type")
                if role not in ("user", "assistant") or msg_type != "message":
                    continue
                content = payload.get("content")
                text = _extract_codex_text(content) if content else ""
                if text:
                    messages.append((role, text, ts))
                    if ts:
                        last_ts = ts

    return {
        "id": sid,
        "cwd": cwd,
        "started": started,
        "last_ts": last_ts,
        "messages": messages,
    }


class CodexSource(Source):
    name = "codex"
    capability = CAPABILITY

    def __init__(self, entry: dict):
        extra = entry.get("extra") or {}
        self._sessions_dir = str(extra.get("sessions_dir") or "")
        self.dir = Path(self._sessions_dir).expanduser() if self._sessions_dir else None
        self.window_hours = float(extra.get("window_hours", 24))
        self.min_messages = int(extra.get("min_messages", 4))

    def prerequisites(self) -> list:
        if not self._sessions_dir:
            return [
                "sources.codex.extra.sessions_dir is not set (codex session store "
                "path) — set it or disable sources.codex "
                "(env: KB_SOURCES__CODEX__EXTRA__SESSIONS_DIR)"
            ]
        if not self.dir or not self.dir.is_dir():
            return [
                f"session store '{self.dir}' does not exist — set "
                "sources.codex.extra.sessions_dir "
                "(env: KB_SOURCES__CODEX__EXTRA__SESSIONS_DIR)"
            ]
        return []

    def read(self, since: str | None):
        cutoff = datetime.now(timezone.utc).timestamp() - self.window_hours * 3600
        if self.dir is None:
            return
        # codex layout: YYYY/MM/DD/rollout-*.jsonl
        for f in sorted(self.dir.glob("*/*/*/rollout-*.jsonl")):
            data = _flatten_codex(f)
            last = data["last_ts"]
            if last is None or last.timestamp() < cutoff:
                continue
            if len(data["messages"]) < self.min_messages:
                continue
            content = build_content(
                [(r, t) for r, t, _ in data["messages"]], ("user", "assistant"))
            if not content:
                continue
            sid = data["id"] or f.stem
            yield IngestItem(
                key=sid,
                content=content,
                ts=to_iso(last),
                metadata={
                    "cwd": data["cwd"],
                    "project": f.parent.parent.name,  # YYYY/MM -> use MM/DD? No, YYYY
                    "date": f.parent.name,  # DD
                    "month": f.parent.parent.name,  # MM
                    "year": f.parent.parent.parent.name,  # YYYY
                },
            )


def factory(entry: dict) -> CodexSource:
    return CodexSource(entry)
