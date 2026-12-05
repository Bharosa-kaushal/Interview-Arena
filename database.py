"""
Database layer for Interview Arena (SQLite).

What is new in this version
---------------------------
* Safe, automatic migration: new columns are ADDED to your existing
  `chats` table. Nothing is deleted or recreated. A backup copy of your
  database is made first (database/chatbot.db.bak-before-v3).
* Every chat belongs to an "owner" (a random id stored in the browser cookie).
  All read / change / delete functions take the owner and only touch that
  owner's chats.
* Custom titles, pinned, archived and share-link support.
"""

import secrets
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from flask import current_app

_ready_paths = set()
_init_lock = threading.Lock()

# Columns added to the old `chats` table by the migration.
CHAT_COLUMNS = {
    "owner_id": "TEXT",
    "title_custom": "INTEGER NOT NULL DEFAULT 0",
    "pinned": "INTEGER NOT NULL DEFAULT 0",
    "archived": "INTEGER NOT NULL DEFAULT 0",
    "share_token": "TEXT",
    "share_enabled": "INTEGER NOT NULL DEFAULT 0",
    "shared_at": "TEXT",
}

# Chat fields that are safe to send to the browser in lists.
LIST_FIELDS = (
    "c.id, c.title, c.company, c.role, c.interview_round, "
    "c.created_at, c.updated_at, c.pinned, c.archived, c.share_enabled"
)


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def db_path():
    return Path(current_app.config["DATABASE_PATH"])


@contextmanager
def _connect():
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row

    try:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=30000")

        yield conn

        conn.commit()

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()


@contextmanager
def connection():
    init_db()

    with _connect() as conn:
        yield conn


# --------------------------------------------------
# MIGRATION
# --------------------------------------------------

def _existing_chat_columns(path):
    """Return the column names of an existing chats table, or None."""
    if not path.exists():
        return None

    conn = sqlite3.connect(path)

    try:
        rows = conn.execute("PRAGMA table_info(chats)").fetchall()
    finally:
        conn.close()

    return {row[1] for row in rows} or None


def _backup_before_migration(path):
    backup = path.with_name(path.name + ".bak-before-v3")

    if backup.exists():
        return

    source = sqlite3.connect(path)
    target = sqlite3.connect(backup)

    try:
        source.backup(target)
    finally:
        target.close()
        source.close()


def init_db():
    """Create tables and add any missing columns. Runs once per database."""
    path = db_path()
    key = str(path.resolve())

    if key in _ready_paths:
        return

    with _init_lock:
        if key in _ready_paths:
            return

        path.parent.mkdir(parents=True, exist_ok=True)

        columns = _existing_chat_columns(path)

        # An older database exists: keep a backup before changing it.
        if columns is not None and not set(CHAT_COLUMNS) <= columns:
            _backup_before_migration(path)

        with _connect() as db:
            db.execute("PRAGMA journal_mode=WAL")

            db.execute("""
                CREATE TABLE IF NOT EXISTS chats (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL DEFAULT 'New Interview',
                    company TEXT NOT NULL,
                    role TEXT NOT NULL,
                    interview_round TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
            """)

            db.execute("""
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    chat_id INTEGER NOT NULL,
                    role TEXT NOT NULL
                        CHECK(role IN ('user', 'assistant')),
                    content TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'complete',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(chat_id)
                        REFERENCES chats(id)
                        ON DELETE CASCADE
                )
            """)

            have = {
                row["name"]
                for row in db.execute("PRAGMA table_info(chats)")
            }

            for name, declaration in CHAT_COLUMNS.items():
                if name not in have:
                    db.execute(
                        f"ALTER TABLE chats ADD COLUMN {name} {declaration}"
                    )

            db.execute("""
                CREATE INDEX IF NOT EXISTS idx_messages_chat
                ON messages(chat_id, id)
            """)

            db.execute("""
                CREATE INDEX IF NOT EXISTS idx_chats_owner
                ON chats(owner_id, archived, pinned, updated_at)
            """)

            db.execute("""
                CREATE UNIQUE INDEX IF NOT EXISTS idx_chats_share
                ON chats(share_token) WHERE share_token IS NOT NULL
            """)

        _ready_paths.add(key)


def claim_legacy_chats(owner_id):
    """
    Chats created before this version have no owner. The first browser that
    opens the app claims them (this is a local, single-user app).
    """
    with connection() as db:
        db.execute(
            "UPDATE chats SET owner_id = ? WHERE owner_id IS NULL",
            (owner_id,)
        )


# --------------------------------------------------
# CHATS
# --------------------------------------------------

def create_chat(company, role, interview_round, welcome, owner_id=None):
    stamp = now()

    with connection() as db:
        cur = db.execute("""
            INSERT INTO chats (
                title, company, role, interview_round,
                created_at, updated_at, owner_id
            )
            VALUES ('New Interview', ?, ?, ?, ?, ?, ?)
        """, (company, role, interview_round, stamp, stamp, owner_id))

        chat_id = cur.lastrowid

        db.execute("""
            INSERT INTO messages (chat_id, role, content, status, created_at)
            VALUES (?, 'assistant', ?, 'complete', ?)
        """, (chat_id, welcome, stamp))

    return chat_id


def _like(term):
    escaped = (
        term.replace("\\", "\\\\")
        .replace("%", "\\%")
        .replace("_", "\\_")
    )
    return f"%{escaped}%"


def list_chats(owner_id, search=None):
    """
    The owner's chats: pinned first, then newest activity first.
    `search` looks in titles and in message text.
    """
    sql = f"""
        SELECT {LIST_FIELDS},
               (SELECT COUNT(*) FROM messages m
                 WHERE m.chat_id = c.id) AS message_count
        FROM chats c
        WHERE c.owner_id = ?
    """
    params = [owner_id]

    if search:
        pattern = _like(search)
        sql += """
            AND (
                c.title LIKE ? ESCAPE '\\'
                OR EXISTS (
                    SELECT 1 FROM messages m
                    WHERE m.chat_id = c.id
                      AND m.content LIKE ? ESCAPE '\\'
                )
            )
        """
        params += [pattern, pattern]

    sql += " ORDER BY c.pinned DESC, c.updated_at DESC, c.id DESC"

    with connection() as db:
        return [dict(row) for row in db.execute(sql, params).fetchall()]


def get_chat(chat_id, owner_id=None):
    """Return one chat. When owner_id is given, only if it belongs to them."""
    sql = "SELECT * FROM chats WHERE id = ?"
    params = [chat_id]

    if owner_id is not None:
        sql += " AND owner_id = ?"
        params.append(owner_id)

    with connection() as db:
        row = db.execute(sql, params).fetchone()

    return dict(row) if row else None


def update_chat(chat_id, owner_id, title=None, pinned=None, archived=None):
    """
    Rename / pin / archive. Returns the updated chat, or None if the chat
    does not exist or is not owned by owner_id.
    Renaming, pinning and archiving do NOT change "last activity".
    """
    with connection() as db:
        row = db.execute(
            "SELECT * FROM chats WHERE id = ? AND owner_id = ?",
            (chat_id, owner_id)
        ).fetchone()

        if not row:
            return None

        new_archived = row["archived"] if archived is None else int(archived)
        new_pinned = row["pinned"] if pinned is None else int(pinned)

        if new_archived:
            if pinned:
                raise ValueError(
                    "Restore this conversation before pinning it."
                )

            new_pinned = 0  # archiving always unpins

        db.execute("""
            UPDATE chats
            SET title = COALESCE(?, title),
                title_custom = CASE WHEN ? IS NULL
                                    THEN title_custom ELSE 1 END,
                pinned = ?,
                archived = ?
            WHERE id = ? AND owner_id = ?
        """, (
            title, title, new_pinned, new_archived, chat_id, owner_id
        ))

        row = db.execute(
            "SELECT * FROM chats WHERE id = ?", (chat_id,)
        ).fetchone()

    return dict(row)


def set_share(chat_id, owner_id, enabled):
    """
    Turn link sharing on or off. Turning it off deletes the token, so an old
    link can never work again, even if sharing is switched on later.
    """
    with connection() as db:
        row = db.execute(
            "SELECT * FROM chats WHERE id = ? AND owner_id = ?",
            (chat_id, owner_id)
        ).fetchone()

        if not row:
            return None

        if enabled:
            if row["share_enabled"] and row["share_token"]:
                token = row["share_token"]
            else:
                token = secrets.token_urlsafe(16)

            db.execute("""
                UPDATE chats
                SET share_token = ?, share_enabled = 1, shared_at = ?
                WHERE id = ?
            """, (token, now(), chat_id))

        else:
            db.execute("""
                UPDATE chats
                SET share_token = NULL, share_enabled = 0, shared_at = NULL
                WHERE id = ?
            """, (chat_id,))

        row = db.execute(
            "SELECT * FROM chats WHERE id = ?", (chat_id,)
        ).fetchone()

    return dict(row)


def get_shared_chat(token):
    """The chat behind a share link, only while sharing is switched on."""
    if not token or len(token) > 64:
        return None

    with connection() as db:
        row = db.execute("""
            SELECT * FROM chats
            WHERE share_token = ? AND share_enabled = 1
        """, (token,)).fetchone()

    return dict(row) if row else None


def delete_chat(chat_id, owner_id):
    with connection() as db:
        cur = db.execute(
            "DELETE FROM chats WHERE id = ? AND owner_id = ?",
            (chat_id, owner_id)
        )

        return cur.rowcount > 0


# --------------------------------------------------
# MESSAGES
# --------------------------------------------------

def save_message(chat_id, role, content, status="complete"):
    stamp = now()

    with connection() as db:
        cur = db.execute("""
            INSERT INTO messages (chat_id, role, content, status, created_at)
            VALUES (?, ?, ?, ?, ?)
        """, (chat_id, role, content, status, stamp))

        message_id = cur.lastrowid

        if role == "user":
            title = content.strip().replace("\n", " ")[:42] or "New Interview"

            # Automatic titles never overwrite a name the user chose.
            db.execute("""
                UPDATE chats
                SET title = CASE
                        WHEN title_custom = 0 AND title = 'New Interview'
                        THEN ? ELSE title END,
                    updated_at = ?
                WHERE id = ?
            """, (title, stamp, chat_id))

        else:
            db.execute(
                "UPDATE chats SET updated_at = ? WHERE id = ?",
                (stamp, chat_id)
            )

    return message_id


def update_message(message_id, content, status):
    with connection() as db:
        cur = db.execute("""
            UPDATE messages SET content = ?, status = ? WHERE id = ?
        """, (content, status, message_id))

        if cur.rowcount == 0:
            return False

        db.execute("""
            UPDATE chats SET updated_at = ?
            WHERE id = (SELECT chat_id FROM messages WHERE id = ?)
        """, (now(), message_id))

    return True


def get_messages(chat_id, limit=None):
    with connection() as db:
        if limit:
            rows = db.execute("""
                SELECT * FROM (
                    SELECT id, role, content, status, created_at
                    FROM messages
                    WHERE chat_id = ?
                    ORDER BY id DESC
                    LIMIT ?
                )
                ORDER BY id ASC
            """, (chat_id, limit)).fetchall()

        else:
            rows = db.execute("""
                SELECT id, role, content, status, created_at
                FROM messages
                WHERE chat_id = ?
                ORDER BY id ASC
            """, (chat_id,)).fetchall()

    return [dict(row) for row in rows]