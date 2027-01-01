"""Shared IMAP mail source for yahoo and gmail.

Credential env vars are declared in the capability; all other locations
(host, caps) come from config ``extra``.
"""

from __future__ import annotations

import email
import logging
import email.header
import email.policy
import os

from .base import Capability, IngestItem, Source

logger = logging.getLogger(__name__)

_CREDENTIALS = {
    "yahoo": "YMAIL_APP_PASSWORD",
    "gmail": "GMAIL_APP_PASSWORD",
}

_EMAIL_ENV = {
    "yahoo": "YMAIL_EMAIL",
    "gmail": "GMAIL_EMAIL",
}

_IMAP_PORT = 993


class ImapMailSource(Source):
    capability: Capability  # set by factory based on provider name

    def __init__(self, name: str, entry: dict):
        self.name = name
        extra = entry.get("extra") or {}
        self.imap_host: str = str(extra.get("imap_host") or "")
        self.max_unseen: int = int(extra.get("max_unseen", 200))
        self.credential: str = _CREDENTIALS.get(name, "")
        # Account address: config `sources.<name>.email` wins; falls back to
        # the provider env var (YMAIL_EMAIL / GMAIL_EMAIL) when unset.
        self.email: str = str(entry.get("email") or "")

    def prerequisites(self) -> list:
        missing = []
        if self.credential and not os.environ.get(self.credential):
            missing.append(
                f"credential env var {self.credential} is not set "
                f"(required by sources.{self.name})"
            )
        if not self.imap_host:
            missing.append(
                f"sources.{self.name}.extra.imap_host is not set "
                f"(IMAP server host for {self.name})"
            )
        return missing

    def read(self, since: str | None):
        if not self.imap_host:
            return
        email_addr = self.email or os.environ.get(
            _EMAIL_ENV.get(self.name, ""), "")
        conn = _imap_connect(self.imap_host, email_addr,
                             os.environ.get(self.credential, ""))
        try:
            conn.select("INBOX")
            status, data = conn.search(None, "UNSEEN")
            if status != "OK":
                # Never swallow IMAP failures silently: a transient NO/BAD here
                # looked identical to "no new mail" (yahoo: 0 items, run ok).
                logger.warning(
                    "source.imap_unseen_failed: %s UNSEEN search failed: "
                    "status=%r", self.name, status)
                return
            if not data or not data[0]:
                return  # genuinely zero unread — not an error
            mids = data[0].split()[: self.max_unseen]
            fetch_fails = 0
            body_skips = 0
            for mid in mids:
                status, msg_data = conn.fetch(
                    mid,
                    "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE MESSAGE-ID)] BODY.PEEK[TEXT])",
                )
                if status != "OK" or not msg_data:
                    fetch_fails += 1
                    continue
                # Providers return fetch literals in DIFFERENT orders
                # (yahoo: HEADER then TEXT; gmail: TEXT then HEADER). Grabbing
                # the first literal loses the body (yahoo -> silent 0 items)
                # or the headers (gmail -> empty FROM/SUBJECT, no Message-ID).
                # Assemble the RFC822 message by matching markers instead.
                header_part = b""
                body_part = b""
                for item in msg_data:
                    if not (isinstance(item, tuple) and len(item) >= 2
                            and isinstance(item[1], bytes)):
                        continue
                    marker = item[0].upper() if isinstance(item[0], bytes) else b""
                    if b"HEADER" in marker:
                        header_part += item[1]
                    else:
                        body_part += item[1]
                if header_part and not header_part.endswith((b"\n\n", b"\r\n\r\n")):
                    header_part += b"\r\n\r\n"
                raw = header_part + body_part
                if not raw:
                    continue
                msg = email.message_from_bytes(raw, policy=email.policy.default)
                key = msg.get("Message-ID") or f"{self.name}-{mid.decode()}"
                subject = _decode_header(msg.get("Subject"))
                from_addr = _decode_header(msg.get("From"))
                body = _extract_body(msg)
                if not body.strip():
                    body_skips += 1
                    continue
                content = f"FROM: {from_addr}\nSUBJECT: {subject}\n\n{body}"
                ts = _parse_date(msg.get("Date"))
                yield IngestItem(
                    key=key,
                    content=content,
                    ts=ts,
                    metadata={
                        "from": from_addr,
                        "subject": subject,
                        "imap_mid": mid.decode() if isinstance(mid, bytes) else str(mid),
                    },
                )
            if fetch_fails or body_skips:
                logger.info(
                    "source.imap_yielded: %s %d/%d items yielded "
                    "(fetch_fails=%d, empty_body_skips=%d)",
                    self.name, len(mids) - fetch_fails - body_skips,
                    len(mids), fetch_fails, body_skips)
        finally:
            conn.logout()

    def close(self) -> None:
        pass


def _decode_header(value) -> str:
    if not value:
        return ""
    try:
        return str(email.header.make_header(email.header.decode_header(str(value))))
    except Exception:
        return str(value)


def _extract_body(msg) -> str:
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_type() == "text/plain":
                payload = part.get_payload(decode=True)
                if payload:
                    return payload.decode(
                        part.get_content_charset() or "utf-8", errors="replace")
        for part in msg.walk():
            if part.get_content_type() == "text/html":
                payload = part.get_payload(decode=True)
                if payload:
                    html = payload.decode(
                        part.get_content_charset() or "utf-8", errors="replace")
                    import re
                    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()
        return ""
    payload = msg.get_payload(decode=True)
    if payload:
        return payload.decode(msg.get_content_charset() or "utf-8", errors="replace")
    return ""


def _parse_date(value) -> str:
    if not value:
        from datetime import datetime, timezone
        return datetime.now(timezone.utc).isoformat(timespec="microseconds")
    try:
        from email.utils import parsedate_to_datetime
        dt = parsedate_to_datetime(str(value))
        if dt is None:
            raise ValueError("unparseable")
        return dt.isoformat(timespec="microseconds")
    except Exception:
        from datetime import datetime, timezone
        return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _imap_connect(host: str, email_addr: str, password: str):
    """Connect to the IMAP server; overridable in tests.

    In production: create an ``imaplib.IMAP4_SSL`` connection, login, return.
    """
    import imaplib

    conn = imaplib.IMAP4_SSL(host, _IMAP_PORT)
    conn.login(email_addr, password)
    return conn


def factory(entry: dict) -> ImapMailSource:
    name = entry.get("name", "")
    if name not in _CREDENTIALS:
        raise ValueError(f"unknown IMAP provider: {name!r}")
    credential = _CREDENTIALS[name]
    cap = Capability(
        runtime=None,
        credential=credential,
        prefix=f"{name}:",
    )
    source = ImapMailSource(name, entry)
    source.capability = cap
    return source
