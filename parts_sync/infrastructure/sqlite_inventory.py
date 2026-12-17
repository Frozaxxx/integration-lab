import sqlite3
from contextlib import closing, contextmanager
from dataclasses import astuple
from pathlib import Path

from ..domain import InventoryChanges, Spare, StockRecord


FIELDS = (
    "spareCode", "spareName", "spareDescription", "spareType",
    "spareStatus", "price", "quantity", "updatedAt",
)
COLUMNS = ", ".join(FIELDS)
SCHEMA = """
CREATE TABLE spares (
    spareCode TEXT PRIMARY KEY NOT NULL,
    spareName TEXT,
    spareDescription TEXT,
    spareType TEXT,
    spareStatus TEXT,
    price TEXT,
    quantity INTEGER,
    updatedAt TEXT,
    active INTEGER NOT NULL CHECK (active IN (0, 1))
)
"""
UPSERT = f"""
INSERT INTO spares ({COLUMNS}, active)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1)
ON CONFLICT(spareCode) DO UPDATE SET
    spareName = excluded.spareName,
    spareDescription = excluded.spareDescription,
    spareType = excluded.spareType,
    spareStatus = excluded.spareStatus,
    price = excluded.price,
    quantity = excluded.quantity,
    updatedAt = excluded.updatedAt,
    active = 1
"""


def ensure_schema(db: sqlite3.Connection) -> None:
    columns = {row[1] for row in db.execute("PRAGMA table_info(spares)")}
    current_columns = {*FIELDS, "active"}
    legacy_columns = current_columns | {"first_seen_at", "last_seen_at", "removed_at"}
    if not columns:
        db.execute(SCHEMA)
    elif columns == legacy_columns:
        db.execute("ALTER TABLE spares RENAME TO spares_legacy")
        db.execute(SCHEMA)
        db.execute(f"INSERT INTO spares ({COLUMNS}, active) SELECT {COLUMNS}, active FROM spares_legacy")
        db.execute("DROP TABLE spares_legacy")
    elif columns != current_columns:
        raise ValueError("Неизвестная схема SQLite. Проверьте файл базы данных.")


class SQLiteInventory:
    def __init__(self, path: Path):
        self.path = path

    @contextmanager
    def transaction(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=30)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            ensure_schema(db)
            yield SQLiteInventoryTransaction(db)

    def all_spares(self) -> list[Spare]:
        if not self.path.is_file():
            raise ValueError("База ещё не создана. Выполните sync.")
        uri = self.path.resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=30)) as db:
            return [Spare(*row) for row in db.execute(f"SELECT {COLUMNS} FROM spares ORDER BY spareCode")]


class SQLiteInventoryTransaction:
    def __init__(self, db: sqlite3.Connection):
        self.db = db

    def records(self) -> dict[str, StockRecord]:
        return {
            row[0]: StockRecord(Spare(*row[:-1]), bool(row[-1]))
            for row in self.db.execute(f"SELECT {COLUMNS}, active FROM spares")
        }

    def apply(self, changes: InventoryChanges) -> None:
        self.db.executemany(UPSERT, (astuple(spare) for spare in (*changes.added, *changes.updated)))
        self.db.executemany(
            "UPDATE spares SET active = 0 WHERE spareCode = ?",
            ((code,) for code in changes.removed),
        )
