"""Storage layer for the notes server.

Deliberately boring: a JSON file and a dict. None of this is MCP-specific --
it is kept in its own module so that `server.py` contains *only* MCP concepts
and you can read that file without domain logic in the way.

That separation is itself the lesson: an MCP server is a thin protocol wrapper
around capabilities your application already has. You do not restructure your
app to "be" an MCP server; you expose a slice of it.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock


def _default_db_path() -> Path:
    """Where notes live on disk.

    Configurable via env var because an MCP server is launched *by the client*
    (Claude Code, Claude Desktop, ...) -- you do not control its working
    directory, so never rely on a relative path.
    """
    if override := os.environ.get("NOTES_DB_PATH"):
        return Path(override).expanduser()
    return Path(__file__).resolve().parents[2] / "notes.json"


@dataclass(slots=True)
class Note:
    id: int
    title: str
    body: str
    tags: list[str] = field(default_factory=list)
    created_at: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


class NoteStore:
    """A tiny CRUD store. Thread-safe enough for a single-process server."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or _default_db_path()
        self._lock = Lock()
        self._notes: dict[int, Note] = {}
        self._next_id = 1
        self._load()

    # ---- persistence -------------------------------------------------

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            # A corrupt store should not stop the server from starting --
            # the client would just see an opaque crash at startup.
            return
        for item in raw.get("notes", []):
            note = Note(**item)
            self._notes[note.id] = note
        self._next_id = max(self._notes, default=0) + 1

    def _save(self) -> None:
        payload = {"notes": [n.to_dict() for n in self._notes.values()]}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        tmp.replace(self.path)  # atomic-ish: never leave a half-written file

    # ---- operations --------------------------------------------------

    def save(self) -> None:
        """Flush to disk. Public so callers that mutate Note objects in place
        (see the retag tool) can persist without reaching into internals."""
        with self._lock:
            self._save()

    def add(self, title: str, body: str, tags: list[str] | None = None) -> Note:
        with self._lock:
            note = Note(
                id=self._next_id,
                title=title,
                body=body,
                tags=sorted({t.strip().lower() for t in (tags or []) if t.strip()}),
                created_at=datetime.now(UTC).isoformat(timespec="seconds"),
            )
            self._notes[note.id] = note
            self._next_id += 1
            self._save()
            return note

    def get(self, note_id: int) -> Note | None:
        return self._notes.get(note_id)

    def delete(self, note_id: int) -> bool:
        with self._lock:
            if note_id not in self._notes:
                return False
            del self._notes[note_id]
            self._save()
            return True

    def all(self) -> list[Note]:
        return sorted(self._notes.values(), key=lambda n: n.id)

    def search(self, query: str, tag: str | None = None) -> list[Note]:
        q = query.lower().strip()
        results = []
        for note in self.all():
            if tag and tag.lower() not in note.tags:
                continue
            if q and q not in note.title.lower() and q not in note.body.lower():
                continue
            results.append(note)
        return results

    def tags(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for note in self._notes.values():
            for tag in note.tags:
                counts[tag] = counts.get(tag, 0) + 1
        return dict(sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])))
