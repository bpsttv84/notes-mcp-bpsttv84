"""Notes MCP server — Lesson 16 homework.

A small SQLite-backed notes store exposed over MCP via stdio.
The client (Claude Desktop) can create, search, update and delete notes,
and read two resources: notes://all (JSON of every note) and notes://stats
(aggregate metrics).
"""
from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from mcp.server.fastmcp import FastMCP

# DB lives next to the server so it works whether launched by Claude Desktop
# (working dir = user home) or from a shell (working dir = project).
DB_PATH = Path(os.environ.get("NOTES_DB_PATH", Path(__file__).parent / "notes.db"))
DB_PATH.parent.mkdir(parents=True, exist_ok=True)

mcp = FastMCP("notes")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def _conn():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    try:
        yield con
        con.commit()
    finally:
        con.close()


def _init_db() -> None:
    with _conn() as con:
        con.execute(
            """
            CREATE TABLE IF NOT EXISTS notes (
              id        INTEGER PRIMARY KEY AUTOINCREMENT,
              title     TEXT    NOT NULL,
              body      TEXT    NOT NULL DEFAULT '',
              tags      TEXT    NOT NULL DEFAULT '',  -- comma-separated, lowercased
              created   TEXT    NOT NULL,
              updated   TEXT    NOT NULL
            )
            """
        )
        con.execute("CREATE INDEX IF NOT EXISTS idx_notes_title ON notes(title)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_notes_updated ON notes(updated DESC)")


_init_db()


@dataclass
class Note:
    id: int
    title: str
    body: str
    tags: list[str]
    created: str
    updated: str

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> "Note":
        raw = row["tags"] or ""
        tags = [t for t in (s.strip() for s in raw.split(",")) if t]
        return cls(
            id=row["id"],
            title=row["title"],
            body=row["body"] or "",
            tags=tags,
            created=row["created"],
            updated=row["updated"],
        )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "title": self.title,
            "body": self.body,
            "tags": self.tags,
            "created": self.created,
            "updated": self.updated,
        }


def _normalize_tags(tags: list[str] | None) -> str:
    if not tags:
        return ""
    seen: list[str] = []
    for raw in tags:
        t = (raw or "").strip().lower()
        if t and t not in seen:
            seen.append(t)
    return ",".join(seen)


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------


@mcp.tool()
def create_note(title: str, body: str = "", tags: list[str] | None = None) -> dict:
    """Create a new note.

    Args:
        title: Required. Short title of the note.
        body: Optional. Free-form Markdown body.
        tags: Optional. List of tags; they are lowercased and de-duplicated.

    Returns:
        The created note as a JSON-compatible dict including its assigned id.
    """
    if not title or not title.strip():
        raise ValueError("title is required and cannot be blank")

    now = _now_iso()
    tags_str = _normalize_tags(tags)

    with _conn() as con:
        cur = con.execute(
            "INSERT INTO notes (title, body, tags, created, updated) VALUES (?, ?, ?, ?, ?)",
            (title.strip(), body or "", tags_str, now, now),
        )
        note_id = cur.lastrowid
        row = con.execute("SELECT * FROM notes WHERE id = ?", (note_id,)).fetchone()

    return Note.from_row(row).to_dict()


@mcp.tool()
def search_notes(query: str, limit: int = 10, tag: str | None = None) -> list[dict]:
    """Search notes by title/body substring, optionally filtered by tag.

    Args:
        query: Required. Case-insensitive substring to find in title or body.
               Pass an empty string to skip the substring filter (then `tag`
               must be provided).
        limit: Optional. Maximum number of results. Defaults to 10, capped at 100.
        tag: Optional. Restrict to notes containing this tag (exact match,
             case-insensitive).

    Returns:
        A list of matching notes, most recently updated first.
    """
    q = (query or "").strip()
    tag_norm = (tag or "").strip().lower()
    if not q and not tag_norm:
        raise ValueError("at least one of query or tag must be provided")

    limit = max(1, min(int(limit), 100))

    clauses: list[str] = []
    params: list = []
    if q:
        clauses.append("(LOWER(title) LIKE ? OR LOWER(body) LIKE ?)")
        like = f"%{q.lower()}%"
        params.extend([like, like])
    if tag_norm:
        clauses.append("(',' || tags || ',') LIKE ?")
        params.append(f"%,{tag_norm},%")

    where = " AND ".join(clauses) if clauses else "1=1"
    sql = f"SELECT * FROM notes WHERE {where} ORDER BY updated DESC LIMIT ?"
    params.append(limit)

    with _conn() as con:
        rows = con.execute(sql, params).fetchall()
    return [Note.from_row(r).to_dict() for r in rows]


@mcp.tool()
def update_note(
    note_id: int,
    title: str | None = None,
    body: str | None = None,
    tags: list[str] | None = None,
) -> dict:
    """Update an existing note. Only fields you pass are changed.

    Args:
        note_id: Required. The id returned by create_note / search_notes.
        title: Optional. New title.
        body: Optional. New body (replaces the previous body entirely).
        tags: Optional. New tag list (replaces the previous tags).

    Returns:
        The updated note as a JSON-compatible dict.
    """
    sets: list[str] = []
    params: list = []
    if title is not None:
        if not title.strip():
            raise ValueError("title cannot be blank")
        sets.append("title = ?")
        params.append(title.strip())
    if body is not None:
        sets.append("body = ?")
        params.append(body)
    if tags is not None:
        sets.append("tags = ?")
        params.append(_normalize_tags(tags))

    if not sets:
        raise ValueError("nothing to update — pass at least one of title/body/tags")

    sets.append("updated = ?")
    params.append(_now_iso())
    params.append(int(note_id))

    with _conn() as con:
        cur = con.execute(f"UPDATE notes SET {', '.join(sets)} WHERE id = ?", params)
        if cur.rowcount == 0:
            raise ValueError(f"note {note_id} not found")
        row = con.execute("SELECT * FROM notes WHERE id = ?", (int(note_id),)).fetchone()

    return Note.from_row(row).to_dict()


@mcp.tool()
def delete_note(note_id: int) -> dict:
    """Delete a note by id.

    Args:
        note_id: Required. The id of the note to remove.

    Returns:
        {"deleted": true, "id": <note_id>} on success.
    """
    with _conn() as con:
        cur = con.execute("DELETE FROM notes WHERE id = ?", (int(note_id),))
        if cur.rowcount == 0:
            raise ValueError(f"note {note_id} not found")
    return {"deleted": True, "id": int(note_id)}


# ---------------------------------------------------------------------------
# Resources
# ---------------------------------------------------------------------------


@mcp.resource("notes://all")
def all_notes() -> str:
    """JSON array of every note, newest first."""
    with _conn() as con:
        rows = con.execute("SELECT * FROM notes ORDER BY updated DESC").fetchall()
    payload = [Note.from_row(r).to_dict() for r in rows]
    return json.dumps(payload, ensure_ascii=False, indent=2)


@mcp.resource("notes://stats")
def stats() -> str:
    """Aggregate stats: total count, tag histogram, recent activity."""
    with _conn() as con:
        total = con.execute("SELECT COUNT(*) AS n FROM notes").fetchone()["n"]
        last = con.execute(
            "SELECT id, title, updated FROM notes ORDER BY updated DESC LIMIT 5"
        ).fetchall()
        all_tags = con.execute("SELECT tags FROM notes WHERE tags <> ''").fetchall()

    tag_counts: dict[str, int] = {}
    for r in all_tags:
        for t in r["tags"].split(","):
            if t:
                tag_counts[t] = tag_counts.get(t, 0) + 1

    payload = {
        "total_notes": total,
        "tag_counts": dict(sorted(tag_counts.items(), key=lambda kv: -kv[1])),
        "recent": [{"id": r["id"], "title": r["title"], "updated": r["updated"]} for r in last],
        "db_path": str(DB_PATH),
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


if __name__ == "__main__":
    mcp.run(transport="stdio")
