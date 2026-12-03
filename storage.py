import csv
import io
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile


SCHEMA = """
CREATE TABLE IF NOT EXISTS spares (
    spareCode TEXT PRIMARY KEY NOT NULL,
    spareName TEXT,
    spareDescription TEXT,
    spareType TEXT,
    spareStatus TEXT,
    price TEXT,
    quantity INTEGER,
    updatedAt TEXT,
    active INTEGER NOT NULL CHECK (active IN (0, 1)),
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    removed_at TEXT
)
"""

SELECT_FIELDS = """
    spareCode, spareName, spareDescription, spareType,
    spareStatus, price, quantity, updatedAt
"""

UPSERT = f"""
INSERT INTO spares ({SELECT_FIELDS}, active, first_seen_at, last_seen_at)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
ON CONFLICT(spareCode) DO UPDATE SET
    spareName = excluded.spareName,
    spareDescription = excluded.spareDescription,
    spareType = excluded.spareType,
    spareStatus = excluded.spareStatus,
    price = excluded.price,
    quantity = excluded.quantity,
    updatedAt = excluded.updatedAt,
    active = 1,
    last_seen_at = excluded.last_seen_at,
    removed_at = NULL
"""


def synchronize(db_path: Path, read_snapshot):
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(db_path, timeout=30)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(SCHEMA)
        snapshot = read_snapshot()
        observed_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        previous = {
            row[0]: (row[:8], row[8])
            for row in db.execute(f"SELECT {SELECT_FIELDS}, active FROM spares")
        }
        added = snapshot.keys() - previous.keys()
        missing_now = {code for code in previous.keys() - snapshot.keys() if previous[code][1]}
        changed = sum(
            snapshot[code] != previous[code][0] or not previous[code][1]
            for code in snapshot.keys() & previous.keys()
        )
        db.executemany(UPSERT, ((*row, observed_at, observed_at) for row in snapshot.values()))
        db.executemany(
            "UPDATE spares SET active = 0, removed_at = ? WHERE spareCode = ?",
            ((observed_at, code) for code in missing_now),
        )
    return len(snapshot), len(added), changed, len(missing_now)


def export_csv(db_path: Path, csv_path: Path):
    if not db_path.is_file():
        raise ValueError("База ещё не создана. Выполните sync.")
    with closing(sqlite3.connect(db_path, timeout=30)) as db:
        rows = db.execute(f"SELECT {SELECT_FIELDS} FROM spares ORDER BY spareCode").fetchall()
    if not rows:
        raise ValueError("В базе нет деталей для выгрузки.")

    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, delimiter=";", lineterminator="\n")
    quoted_writer = csv.writer(buffer, delimiter=";", lineterminator="\n", quoting=csv.QUOTE_ALL)
    for row in rows:
        # Обычный формат API не требует кавычек, но специальные символы надо экранировать.
        if any(isinstance(value, str) and "\r" in value for value in row):
            quoted_writer.writerow(row)
        else:
            writer.writerow(row)
    payload = buffer.getvalue().encode("utf-8")

    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=csv_path.parent, delete=False) as temp:
        temp_path = Path(temp.name)
    try:
        temp_path.write_bytes(payload)
        temp_path.replace(csv_path)
    finally:
        temp_path.unlink(missing_ok=True)
    return payload, len(rows)
