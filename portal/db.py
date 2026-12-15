"""SQLite persistence for the print station."""

from __future__ import annotations

import json
import os
import sqlite3
import time
from contextlib import contextmanager

SCHEMA = """
CREATE TABLE IF NOT EXISTS files (
    id            TEXT PRIMARY KEY,
    source        TEXT NOT NULL,
    remote_id     TEXT NOT NULL,
    folder_path   TEXT NOT NULL,
    folder_name   TEXT NOT NULL,
    name          TEXT NOT NULL,
    ext           TEXT,
    size          INTEGER,
    modified      TEXT,
    pages         INTEGER,
    mime          TEXT,
    printable     INTEGER NOT NULL DEFAULT 1,
    why           TEXT,
    rel_path      TEXT,
    meta_json     TEXT,
    thumb_sha     TEXT,
    downloaded_at REAL,
    created_at    REAL NOT NULL,
    UNIQUE (source, remote_id)
);
CREATE INDEX IF NOT EXISTS idx_files_source ON files(source);
CREATE INDEX IF NOT EXISTS idx_files_folder ON files(folder_path);

CREATE TABLE IF NOT EXISTS folders (
    id          TEXT PRIMARY KEY,
    source      TEXT NOT NULL,
    path        TEXT NOT NULL,
    parent_path TEXT NOT NULL DEFAULT '',
    name        TEXT NOT NULL,
    depth       INTEGER NOT NULL DEFAULT 0,
    modified    TEXT,
    crawled_at  REAL
);
CREATE INDEX IF NOT EXISTS idx_folders_source ON folders(source);

CREATE TABLE IF NOT EXISTS jobs (
    id         TEXT PRIMARY KEY,
    lp_id      TEXT,
    printer    TEXT,
    name       TEXT,
    payload    TEXT NOT NULL,
    status     TEXT NOT NULL,
    pages      INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    client_ip  TEXT,
    error      TEXT
);
CREATE INDEX IF NOT EXISTS idx_jobs_created ON jobs(created_at);

CREATE TABLE IF NOT EXISTS sync_state (
    source       TEXT PRIMARY KEY,
    status       TEXT NOT NULL DEFAULT 'idle',
    last_started REAL,
    last_ok      REAL,
    error        TEXT,
    detail       TEXT
);

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT
);
"""


class DB:
    def __init__(self, path: str):
        self.path = path
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self.init()

    @contextmanager
    def _conn(self):
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=30000")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init(self) -> None:
        with self._conn() as conn:
            conn.executescript(SCHEMA)

    # ------------------------------------------------------------------ files
    def replace_source(self, source: str, files: list[dict], folders: list[dict]) -> None:
        """Atomically swap the file/folder rows for one source.

        Rows that disappear are deleted; surviving rows keep their cached page
        count when the file content (size + modified) has not changed.
        """
        now = time.time()
        with self._conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            for f in files:
                conn.execute(
                    """
                    INSERT INTO files (id, source, remote_id, folder_path, folder_name,
                                       name, ext, size, modified, mime, printable, why,
                                       rel_path, created_at)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(id) DO UPDATE SET
                        folder_path = excluded.folder_path,
                        folder_name = excluded.folder_name,
                        name        = excluded.name,
                        ext         = excluded.ext,
                        size        = excluded.size,
                        modified    = excluded.modified,
                        mime        = excluded.mime,
                        printable   = excluded.printable,
                        why         = excluded.why,
                        rel_path    = excluded.rel_path,
                        pages = CASE
                            WHEN files.size IS excluded.size
                             AND files.modified IS excluded.modified
                            THEN files.pages ELSE NULL END,
                        downloaded_at = CASE
                            WHEN files.size IS excluded.size
                             AND files.modified IS excluded.modified
                            THEN files.downloaded_at ELSE NULL END
                    """,
                    (
                        f["id"], source, f["remote_id"], f["folder_path"], f["folder_name"],
                        f["name"], f.get("ext"), f.get("size"), f.get("modified"),
                        f.get("mime"), 1 if f.get("printable", True) else 0,
                        f.get("why"), f.get("rel_path"), now,
                    ),
                )
            keep = [f["id"] for f in files]
            if keep:
                marks = ",".join("?" * len(keep))
                conn.execute(
                    f"DELETE FROM files WHERE source=? AND id NOT IN ({marks})",
                    [source, *keep],
                )
            else:
                conn.execute("DELETE FROM files WHERE source=?", (source,))

            conn.execute("DELETE FROM folders WHERE source=?", (source,))
            for d in folders:
                conn.execute(
                    "INSERT OR REPLACE INTO folders (id, source, path, parent_path, name, depth, modified, crawled_at)"
                    " VALUES (?,?,?,?,?,?,?,?)",
                    (d["id"], source, d["path"], d.get("parent_path", ""), d["name"],
                     d.get("depth", 0), d.get("modified"), now),
                )

    def get_file(self, full_id: str) -> dict | None:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM files WHERE id=?", (full_id,)).fetchone()
        return dict(row) if row else None

    def get_file_by_remote(self, source: str, remote_id: str) -> dict | None:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT * FROM files WHERE source=? AND remote_id=?", (source, remote_id)
            ).fetchone()
        return dict(row) if row else None

    def all_files(self, sources: list[str] | None = None) -> list[dict]:
        with self._conn() as conn:
            if sources is not None:
                if not sources:
                    return []
                marks = ",".join("?" * len(sources))
                rows = conn.execute(
                    f"SELECT * FROM files WHERE source IN ({marks}) ORDER BY name", sources
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM files ORDER BY name").fetchall()
        return [dict(r) for r in rows]

    def delete_source(self, source: str) -> None:
        """Remove every indexed row and sync-state row for one source."""
        with self._conn() as conn:
            conn.execute("DELETE FROM files WHERE source=?", (source,))
            conn.execute("DELETE FROM folders WHERE source=?", (source,))
            conn.execute("DELETE FROM sync_state WHERE source=?", (source,))

    def all_folders(self) -> list[dict]:
        with self._conn() as conn:
            rows = conn.execute("SELECT * FROM folders ORDER BY path").fetchall()
        return [dict(r) for r in rows]

    def update_file_meta(self, full_id: str, pages: int | None, downloaded: bool = True) -> None:
        with self._conn() as conn:
            if pages is None:
                conn.execute(
                    "UPDATE files SET downloaded_at=? WHERE id=?",
                    (time.time() if downloaded else None, full_id),
                )
            else:
                conn.execute(
                    "UPDATE files SET pages=?, downloaded_at=? WHERE id=?",
                    (pages, time.time() if downloaded else None, full_id),
                )

    def counts(self) -> dict:
        with self._conn() as conn:
            row = conn.execute("SELECT COUNT(*) AS n, COALESCE(SUM(pages),0) AS p FROM files").fetchone()
        return {"files": row["n"], "pages": row["p"]}

    # ------------------------------------------------------------------ sync
    def set_sync(self, source: str, status: str, error: str | None = None,
                 detail: str | None = None, started: bool = False) -> None:
        now = time.time()
        with self._conn() as conn:
            conn.execute("INSERT OR IGNORE INTO sync_state (source) VALUES (?)", (source,))
            if started:
                conn.execute(
                    "UPDATE sync_state SET status=?, last_started=?, error=?, detail=? WHERE source=?",
                    (status, now, error, detail, source),
                )
            elif status == "ok":
                conn.execute(
                    "UPDATE sync_state SET status=?, last_ok=?, error=?, detail=? WHERE source=?",
                    (status, now, error, detail, source),
                )
            else:
                conn.execute(
                    "UPDATE sync_state SET status=?, error=?, detail=? WHERE source=?",
                    (status, error, detail, source),
                )

    def sync_status(self) -> dict:
        with self._conn() as conn:
            rows = conn.execute("SELECT * FROM sync_state").fetchall()
            counts = {
                r["source"]: r["n"]
                for r in conn.execute(
                    "SELECT source, COUNT(*) AS n FROM files GROUP BY source"
                ).fetchall()
            }
        out = {}
        for r in rows:
            d = dict(r)
            d["count"] = counts.get(d["source"], 0)
            out[d["source"]] = d
        return out

    def synced_recently(self, source: str, ttl_seconds: float) -> bool:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT last_ok FROM sync_state WHERE source=?", (source,)
            ).fetchone()
        return bool(row and row["last_ok"] and (time.time() - row["last_ok"]) < ttl_seconds)

    # ------------------------------------------------------------------ jobs
    def add_job(self, job_id: str, printer: str, name: str, payload: dict,
                pages: int, status: str, client_ip: str) -> None:
        now = time.time()
        with self._conn() as conn:
            conn.execute(
                "INSERT INTO jobs (id, printer, name, payload, status, pages, created_at, updated_at, client_ip)"
                " VALUES (?,?,?,?,?,?,?,?,?)",
                (job_id, printer, name, json.dumps(payload), status, pages, now, now, client_ip),
            )

    def update_job(self, job_id: str, *, lp_id: str | None = None, status: str | None = None,
                   error: str | None = None) -> None:
        sets, vals = ["updated_at=?"], [time.time()]
        if lp_id is not None:
            sets.append("lp_id=?")
            vals.append(lp_id)
        if status is not None:
            sets.append("status=?")
            vals.append(status)
        if error is not None:
            sets.append("error=?")
            vals.append(error)
        vals.append(job_id)
        with self._conn() as conn:
            conn.execute(f"UPDATE jobs SET {', '.join(sets)} WHERE id=?", vals)

    def get_job(self, job_id: str) -> dict | None:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        return dict(row) if row else None

    def recent_jobs(self, limit: int = 20) -> list[dict]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(r) for r in rows]

    def active_jobs(self) -> list[dict]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM jobs WHERE status IN ('submitted','queued','processing')"
                " ORDER BY created_at"
            ).fetchall()
        return [dict(r) for r in rows]

    # --------------------------------------------------------------- settings
    def get_setting(self, key: str) -> str | None:
        with self._conn() as conn:
            row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row["value"] if row else None

    def delete_setting(self, key: str) -> None:
        with self._conn() as conn:
            conn.execute("DELETE FROM settings WHERE key=?", (key,))

    def set_setting(self, key: str, value: str) -> None:
        with self._conn() as conn:
            conn.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?)"
                " ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, value),
            )
