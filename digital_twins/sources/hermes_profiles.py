"""hermesprofiles custom source: ingest sessions from ALL Hermes profiles.

Why this exists: the built-in ``hermes`` source shells out to the container's
``hermes sessions export`` CLI, which (a) only sees the active profile and
(b) in image v0.19.0 crashes with ``TypeError: Object of type bytes is not
JSON serializable`` on profiles whose session records contain bytes fields.
This source instead reads each profile's ``state.db`` directly (read-only
SQLite), which is CLI-version-independent and needs no staging files.

Container setup (digital-twins):
  -v <host Hermes home>:/host-hermes:ro
  -e HERMES_HOME=/host-hermes

Config (built-in source, no entrypoint needed):
  sources.hermesprofiles:
    enabled: true
    extra:
      window_hours: 24     # export lookback (use 87600 for a full backfill)
      min_messages: 2      # skip trivial sessions
      profiles: ""         # comma-separated override; empty = auto-discover

Item keys are "<profile>/<session_id>" so the same session id in two profiles
cannot collide. Transcripts keep user/assistant/system prose only (tool
messages excluded) and truncate at 8000 chars via the shared build_content.
"""

from __future__ import annotations

import logging
import os

logger = logging.getLogger(__name__)
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from .base import Capability, IngestItem, Source
from .session import build_content, extract_text

CAPABILITY = Capability(runtime="hermes", credential=None, prefix="hermesprofiles:")

_ROLES = ("user", "assistant", "system")


def discover_profiles(hermes_home: Path) -> list:
    """[(profile_name, state_db_path)] — default first, then profiles/<name>."""
    out = []
    if (hermes_home / "state.db").exists():
        out.append(("default", hermes_home / "state.db"))
    prof_dir = hermes_home / "profiles"
    if prof_dir.is_dir():
        for d in sorted(prof_dir.iterdir()):
            if d.is_dir() and (d / "state.db").exists():
                out.append((d.name, d / "state.db"))
    return out


def _iso_from_epoch_seconds(ts) -> str:
    """Hermes state.db stores epoch SECONDS (session.py parse_ts expects
    epoch millis — do NOT use it here)."""
    try:
        dt = datetime.fromtimestamp(float(ts), tz=timezone.utc)
    except (TypeError, ValueError, OSError, OverflowError):
        dt = datetime.now(timezone.utc)
    return dt.isoformat(timespec="microseconds")


class HermesProfilesSource(Source):
    name = "hermesprofiles"
    capability = CAPABILITY

    def __init__(self, entry: dict):
        extra = entry.get("extra") or {}
        self.window_hours = int(extra.get("window_hours", 24))
        self.min_messages = int(extra.get("min_messages", 2))
        raw = str(extra.get("profiles", "") or "").strip()
        self.profiles_override = (
            [p.strip() for p in raw.split(",") if p.strip()] if raw else None
        )

    def prerequisites(self) -> list:
        errs = []
        home = os.environ.get("HERMES_HOME", "")
        if not home:
            errs.append(
                "HERMES_HOME not set — mount the host Hermes home directory "
                "set HERMES_HOME to it"
            )
        elif not discover_profiles(Path(home)):
            errs.append(f"HERMES_HOME={home} exposes no profile state.db files")
        return errs

    def read(self, since):
        import time

        home = Path(os.environ.get("HERMES_HOME", ""))
        all_profiles = discover_profiles(home)
        if self.profiles_override:
            by_name = {n: p for n, p in all_profiles}
            all_profiles = [
                (n, by_name[n]) for n in self.profiles_override if n in by_name
            ]
        cutoff = time.time() - self.window_hours * 3600

        for profile, db_path in all_profiles:
            n = 0
            try:
                db = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
            except sqlite3.Error as e:
                logger.warning(
                    "source.hermesprofiles_open_failed: profile %r: open failed: %s",
                    profile, e)
                continue
            try:
                sessions = db.execute(
                    "SELECT id, title, started_at, model FROM sessions "
                    "WHERE started_at >= ? AND message_count >= ? "
                    "ORDER BY started_at",
                    (cutoff, self.min_messages),
                ).fetchall()
                for sid, title, started_at, model in sessions:
                    msgs = db.execute(
                        "SELECT role, content FROM messages "
                        "WHERE session_id = ? AND role IN ('user','assistant','system') "
                        "AND content IS NOT NULL ORDER BY timestamp",
                        (sid,),
                    ).fetchall()
                    content = build_content(
                        [(role, extract_text(content_)) for role, content_ in msgs],
                        _ROLES,
                    )
                    if not content:
                        continue
                    n += 1
                    yield IngestItem(
                        key=f"{profile}/{sid}",
                        content=content,
                        ts=_iso_from_epoch_seconds(started_at),
                        metadata={"profile": profile, "title": title,
                                  "model": model},
                    )
            except sqlite3.Error as e:
                # One bad profile must not kill the whole run.
                logger.warning(
                    "source.hermesprofiles_db_error: profile %r: db error: %s",
                    profile, e)
            finally:
                db.close()
            logger.info(
                "source.hermesprofiles_yielded: profile %r: %d session(s) yielded",
                profile, n)


def make_source(entry: dict) -> Source:
    return HermesProfilesSource(entry)


def factory(entry: dict) -> HermesProfilesSource:
    """Built-in registry entry point (sources/__init__.py)."""
    return HermesProfilesSource(entry)
