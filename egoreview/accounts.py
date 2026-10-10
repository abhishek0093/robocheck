"""Named reviewer accounts and sign-in sessions in SQLite (no roles; parent design Step 3b)."""
import hashlib
import hmac
import secrets
import sqlite3
import threading
import time
from pathlib import Path

SESSION_SECONDS = 12 * 3600  # eng review D6: 12-hour sessions, then sign in again


def _hash(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)


class Accounts:
    def __init__(self, path: Path, clock=time.time):
        self.clock = clock
        self.lock = threading.Lock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.executescript(
            "CREATE TABLE IF NOT EXISTS users (username TEXT PRIMARY KEY, salt BLOB NOT NULL, hash BLOB NOT NULL);"
            "CREATE TABLE IF NOT EXISTS sessions (token TEXT PRIMARY KEY, username TEXT NOT NULL, expires_at REAL NOT NULL);"
        )

    def has_users(self) -> bool:
        with self.lock:
            return self.db.execute("SELECT 1 FROM users LIMIT 1").fetchone() is not None

    def add_user(self, username: str, password: str) -> None:
        if not username or not password:
            raise ValueError("username and password must not be empty")
        salt = secrets.token_bytes(16)
        with self.lock, self.db:
            self.db.execute("INSERT INTO users VALUES (?, ?, ?)", (username, salt, _hash(password, salt)))

    def sync_user(self, username: str, password: str) -> str:
        """Make username sign in with password; a changed password ends that user's sessions."""
        if self.verify(username, password):
            return "unchanged"
        with self.lock:
            exists = self.db.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone() is not None
        salt = secrets.token_bytes(16)
        with self.lock, self.db:
            self.db.execute("INSERT OR REPLACE INTO users VALUES (?, ?, ?)", (username, salt, _hash(password, salt)))
            self.db.execute("DELETE FROM sessions WHERE username = ?", (username,))
        return "password updated" if exists else "created"

    def verify(self, username: str, password: str) -> bool:
        with self.lock:
            row = self.db.execute("SELECT salt, hash FROM users WHERE username = ?", (username,)).fetchone()
        return row is not None and hmac.compare_digest(_hash(password, row[0]), row[1])

    def start_session(self, username: str) -> str:
        token = secrets.token_urlsafe(32)
        with self.lock, self.db:
            self.db.execute("INSERT INTO sessions VALUES (?, ?, ?)", (token, username, self.clock() + SESSION_SECONDS))
        return token

    def user_for(self, token: str | None) -> str | None:
        if not token:
            return None
        with self.lock, self.db:
            self.db.execute("DELETE FROM sessions WHERE expires_at <= ?", (self.clock(),))
            row = self.db.execute("SELECT username FROM sessions WHERE token = ?", (token,)).fetchone()
        return row[0] if row else None

    def end_session(self, token: str | None) -> None:
        with self.lock, self.db:
            self.db.execute("DELETE FROM sessions WHERE token = ?", (token or "",))
