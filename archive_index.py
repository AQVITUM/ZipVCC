"""Private, disposable SQLite index for one generation of a ZipVCC archive."""
from contextlib import closing
import hashlib
import json
import re
import sqlite3
import zlib


def checksum(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def verified(path, fingerprint):
    return (fingerprint and not path.is_symlink() and path.is_file()
            and checksum(path) == fingerprint)


def open_index(path):
    return closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True))


def checkpoint(path):
    with open_index(path) as db:
        db.execute("SELECT rowid FROM terms LIMIT 0")  # Require the same tokenizer on resume.
        raw, = db.execute("SELECT state FROM checkpoint").fetchone()
        return json.loads(zlib.decompress(raw))


# Python IGNORECASE also matches these four non-ASCII characters to ASCII.
ASCII_FOLDS = str.maketrans("İıſK", "iisk")


def match_query(query, *, unicode_terms=False):
    # A necessary condition only. Verify each candidate in the original ZIP text.
    pattern = r"\w{3,16}" if unicode_terms else "[a-zA-Z0-9_]{3,16}"
    word = max(re.findall(pattern, query), key=len, default="").lower()
    return " AND ".join(dict.fromkeys(f'"{word[i:i+3]}"' for i in range(len(word) - 2)))


def candidates(path, fingerprint, query, start):
    """Return None to use the exact legacy scan if indexing is unavailable."""
    expression = match_query(query)
    if not expression or not verified(path, fingerprint):
        return None
    with open_index(path) as db:
        return [line for line, in db.execute(
            "SELECT rowid FROM terms WHERE terms MATCH ? AND rowid > ? ORDER BY rowid",
            (expression, start))]


def prompt_candidates(path, fingerprint, terms):
    if not verified(path, fingerprint):
        return None
    with open_index(path) as db:
        return {line for term in terms for line, in db.execute(
            "SELECT rowid FROM terms WHERE terms MATCH ? ORDER BY rowid DESC LIMIT 8",
            (match_query(term, unicode_terms=True),))}


def update(path, state, rows, results, terms):
    """Append postings and save sanitized projection state. Never store raw response items."""
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA journal_mode=MEMORY")
        db.execute("PRAGMA temp_store=MEMORY")
        db.execute("CREATE TABLE IF NOT EXISTS checkpoint (state BLOB)")
        db.execute("CREATE TABLE IF NOT EXISTS tools (line INTEGER PRIMARY KEY, name TEXT)")
        db.execute("""CREATE VIRTUAL TABLE IF NOT EXISTS terms USING fts5(
                      text, content='', detail=none, tokenize='trigram')""")
        db.execute("DELETE FROM checkpoint")
        db.execute("INSERT INTO checkpoint VALUES (?)", (zlib.compress(json.dumps(state).encode(), 1),))
        db.executemany("INSERT INTO tools VALUES (?, ?)", ((n, name) for n, name, _ in results))
        db.executemany("INSERT INTO terms(rowid, text) VALUES (?, ?)",
                       ((n, t if t.isascii() else t.translate(ASCII_FOLDS)) for n, t in rows.items()))
        db.commit()

        # Bound decompression on long threads. Keep recent outputs and older matching rows.
        selected = dict(db.execute("SELECT line, name FROM tools ORDER BY line DESC LIMIT 256"))
        for term in terms:
            if expression := match_query(term, unicode_terms=True):
                selected.update(db.execute("""
                    SELECT terms.rowid, name FROM terms JOIN tools ON line = terms.rowid
                    WHERE terms MATCH ? ORDER BY terms.rowid DESC LIMIT 8""", (expression,)))
        return selected
