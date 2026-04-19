from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path

from .models import PriceSnapshot

SCHEMA = """
CREATE TABLE IF NOT EXISTS snapshots (
    commodity_code TEXT NOT NULL,
    commodity_name TEXT NOT NULL,
    quote_date TEXT NOT NULL,
    reference_price REAL NOT NULL,
    unit TEXT NOT NULL,
    source_name TEXT NOT NULL,
    source_url TEXT NOT NULL,
    capture_method TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    raw_text TEXT NOT NULL,
    spec TEXT NOT NULL,
    PRIMARY KEY (commodity_code, quote_date)
);

CREATE TABLE IF NOT EXISTS failures (
    source_key TEXT PRIMARY KEY,
    failure_count INTEGER NOT NULL,
    last_error TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sent_alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    commodity_code TEXT NOT NULL,
    risk_level TEXT NOT NULL,
    sent_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS lark_record_bindings (
    table_name TEXT NOT NULL,
    unique_key TEXT NOT NULL,
    record_id TEXT NOT NULL,
    PRIMARY KEY (table_name, unique_key)
);
"""


class StateStore:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as conn:
            conn.executescript(SCHEMA)

    @contextmanager
    def connection(self):
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def upsert_snapshot(self, snapshot: PriceSnapshot) -> bool:
        existing = None
        with self.connection() as conn:
            existing = conn.execute(
                "SELECT * FROM snapshots WHERE commodity_code = ? AND quote_date = ?",
                (snapshot.commodity_code, snapshot.quote_date.isoformat()),
            ).fetchone()

            conn.execute(
                """
                INSERT INTO snapshots (
                    commodity_code, commodity_name, quote_date, reference_price, unit,
                    source_name, source_url, capture_method, fetched_at, raw_text, spec
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(commodity_code, quote_date) DO UPDATE SET
                    commodity_name=excluded.commodity_name,
                    reference_price=excluded.reference_price,
                    unit=excluded.unit,
                    source_name=excluded.source_name,
                    source_url=excluded.source_url,
                    capture_method=excluded.capture_method,
                    fetched_at=excluded.fetched_at,
                    raw_text=excluded.raw_text,
                    spec=excluded.spec
                """,
                (
                    snapshot.commodity_code,
                    snapshot.commodity_name,
                    snapshot.quote_date.isoformat(),
                    snapshot.reference_price,
                    snapshot.unit,
                    snapshot.source_name,
                    snapshot.source_url,
                    snapshot.capture_method,
                    snapshot.fetched_at.isoformat(),
                    snapshot.raw_text,
                    snapshot.spec,
                ),
            )

        if existing is None:
            return True

        return any(
            [
                float(existing["reference_price"]) != snapshot.reference_price,
                existing["unit"] != snapshot.unit,
                existing["source_name"] != snapshot.source_name,
                existing["source_url"] != snapshot.source_url,
                existing["raw_text"] != snapshot.raw_text,
            ]
        )

    def list_snapshots(self, commodity_code: str, limit: int = 120) -> list[PriceSnapshot]:
        with self.connection() as conn:
            rows = conn.execute(
                """
                SELECT * FROM (
                    SELECT * FROM snapshots
                    WHERE commodity_code = ?
                    ORDER BY quote_date DESC
                    LIMIT ?
                )
                ORDER BY quote_date ASC
                """,
                (commodity_code, limit),
            ).fetchall()
        return [self._row_to_snapshot(row) for row in rows]

    def increment_failure(self, source_key: str, error: str) -> int:
        now = datetime.now().isoformat()
        with self.connection() as conn:
            row = conn.execute(
                "SELECT failure_count FROM failures WHERE source_key = ?",
                (source_key,),
            ).fetchone()
            next_count = (int(row["failure_count"]) if row else 0) + 1
            conn.execute(
                """
                INSERT INTO failures (source_key, failure_count, last_error, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(source_key) DO UPDATE SET
                    failure_count=excluded.failure_count,
                    last_error=excluded.last_error,
                    updated_at=excluded.updated_at
                """,
                (source_key, next_count, error, now),
            )
        return next_count

    def reset_failure(self, source_key: str) -> None:
        with self.connection() as conn:
            conn.execute("DELETE FROM failures WHERE source_key = ?", (source_key,))

    def get_failure_count(self, source_key: str) -> int:
        with self.connection() as conn:
            row = conn.execute(
                "SELECT failure_count FROM failures WHERE source_key = ?",
                (source_key,),
            ).fetchone()
        return int(row["failure_count"]) if row else 0

    def should_send_alert(self, commodity_code: str, risk_level: str, now: datetime) -> bool:
        if risk_level not in {"黄灯", "红灯"}:
            return False

        cutoff = (now - timedelta(hours=24)).isoformat()
        severity = {"黄灯": 1, "红灯": 2}
        with self.connection() as conn:
            rows = conn.execute(
                """
                SELECT risk_level FROM sent_alerts
                WHERE commodity_code = ? AND sent_at >= ?
                """,
                (commodity_code, cutoff),
            ).fetchall()
        if not rows:
            return True

        highest_existing = max(severity.get(row["risk_level"], 0) for row in rows)
        return severity[risk_level] > highest_existing

    def mark_alert_sent(self, commodity_code: str, risk_level: str, now: datetime) -> None:
        with self.connection() as conn:
            conn.execute(
                "INSERT INTO sent_alerts (commodity_code, risk_level, sent_at) VALUES (?, ?, ?)",
                (commodity_code, risk_level, now.isoformat()),
            )

    def hydrate_alert_sent(self, commodity_code: str, risk_level: str, sent_at: datetime) -> None:
        self.mark_alert_sent(commodity_code, risk_level, sent_at)

    def get_lark_record_id(self, table_name: str, unique_key: str) -> str | None:
        with self.connection() as conn:
            row = conn.execute(
                """
                SELECT record_id FROM lark_record_bindings
                WHERE table_name = ? AND unique_key = ?
                """,
                (table_name, unique_key),
            ).fetchone()
        return str(row["record_id"]) if row else None

    def save_lark_record_id(self, table_name: str, unique_key: str, record_id: str) -> None:
        with self.connection() as conn:
            conn.execute(
                """
                INSERT INTO lark_record_bindings (table_name, unique_key, record_id)
                VALUES (?, ?, ?)
                ON CONFLICT(table_name, unique_key) DO UPDATE SET
                    record_id=excluded.record_id
                """,
                (table_name, unique_key, record_id),
            )

    @staticmethod
    def _row_to_snapshot(row: sqlite3.Row) -> PriceSnapshot:
        return PriceSnapshot(
            commodity_code=row["commodity_code"],
            commodity_name=row["commodity_name"],
            quote_date=date.fromisoformat(row["quote_date"]),
            reference_price=float(row["reference_price"]),
            unit=row["unit"],
            source_name=row["source_name"],
            source_url=row["source_url"],
            capture_method=row["capture_method"],
            fetched_at=datetime.fromisoformat(row["fetched_at"]),
            raw_text=row["raw_text"],
            spec=row["spec"],
        )
