"""An independent, redacted observation stream for each scoping run."""

import os
from datetime import UTC, datetime
from urllib.parse import urlsplit
from uuid import uuid4

from langgraph.config import get_config, get_stream_writer

from deep_research.event_journal import EventIdentity, EventJournal, journal_path
from deep_research.scoping_contract import public_url
from deep_research.scoping_reads import safe_query


def get_scoping_journal():
    path = journal_path()
    if not path:
        return None
    days = int(os.getenv("ATLAS_EVENT_RETENTION_DAYS", "30"))
    if not 1 <= days <= 3650:
        raise ValueError("Invalid retention")
    return EventJournal(path.with_name(path.stem + "-scoping.sqlite3"), retention_seconds=days * 86400)


class ScopingEvents:
    def __init__(self, state):
        ids = get_config()["configurable"]
        self.writer = get_stream_writer()
        self.identity = EventIdentity(
            str(ids["thread_id"]),
            str(ids["run_id"]),
            state["active_research_id"],
            state["active_turn_id"],
        )
        self.sequence = 0
        self.gap = False
        try:
            self.journal = get_scoping_journal()
            if self.journal:
                self.sequence = self.journal.begin(self.identity)
        except Exception:
            self.journal = None
            self.gap = True

    def emit(self, kind, *, query=None, url=None, attempts=None, reason=None):
        self.sequence += 1
        event = dict(
            version=1,
            id=str(uuid4()),
            **self.identity.public(),
            sequence=self.sequence,
            kind=kind,
            at=datetime.now(UTC).isoformat(),
        )
        if attempts is not None:
            event["attempts"] = attempts
        if reason in ("generation", "deadline", "unavailable", "transient"):
            event["reason"] = reason
        try:
            if query:
                event["query"] = safe_query(query)
            if url:
                event["url"] = urlsplit(public_url(url))._replace(query="", fragment="").geturl()
        except ValueError:
            pass
        if self.journal:
            try:
                self.journal.append(self.identity, event)
            except Exception:
                self.gap = True
        try:
            self.writer({"type": "atlas.scoping_event", "event": event})
        except Exception:
            pass

    def close(self):
        if self.journal:
            try:
                self.journal.finish(self.identity, self.sequence, gap=self.gap)
            except Exception:
                pass
