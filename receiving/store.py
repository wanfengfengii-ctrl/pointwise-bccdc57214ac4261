import json
import sqlite3
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class SheetRecord:
    batch_id: int
    sheet_id: str
    page_number: int
    first_result: dict


@dataclass(frozen=True, slots=True)
class DeliverySnapshot:
    delivery_id: int
    batch_id: int
    edition_id: int
    pages: tuple[dict, ...]

    def to_data(self) -> dict:
        return {'delivery_id': self.delivery_id, 'batch_id': self.batch_id,
                'edition_id': self.edition_id, 'pages': list(self.pages)}


def create_receiving_schema(connection: sqlite3.Connection) -> None:
    connection.execute('''
        CREATE TABLE IF NOT EXISTS received_sheets (
            batch_id INTEGER NOT NULL REFERENCES press_jobs (id),
            sheet_id TEXT NOT NULL,
            page_number INTEGER NOT NULL CHECK (page_number > 0),
            first_result TEXT NOT NULL,
            PRIMARY KEY (batch_id, sheet_id),
            UNIQUE (batch_id, page_number)
        )
    ''')
    connection.execute('''
        CREATE TABLE IF NOT EXISTS deliveries (
            id INTEGER PRIMARY KEY,
            batch_id INTEGER NOT NULL UNIQUE REFERENCES press_jobs (id),
            edition_id INTEGER NOT NULL REFERENCES editions (id),
            pages TEXT NOT NULL
        )
    ''')


def _sheet(row: sqlite3.Row) -> SheetRecord:
    return SheetRecord(row['batch_id'], row['sheet_id'], row['page_number'], json.loads(row['first_result']))


def _delivery(row: sqlite3.Row | None) -> DeliverySnapshot | None:
    if row is None:
        return None
    return DeliverySnapshot(row['id'], row['batch_id'], row['edition_id'], tuple(json.loads(row['pages'])))


class ReceivingStore:
    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection

    def get_sheet(self, batch_id: int, sheet_id: str) -> SheetRecord | None:
        row = self.connection.execute('''
            SELECT * FROM received_sheets WHERE batch_id = ? AND sheet_id = ?
        ''', (batch_id, sheet_id)).fetchone()
        return _sheet(row) if row is not None else None

    def list_sheets(self, batch_id: int) -> tuple[SheetRecord, ...]:
        rows = self.connection.execute('''
            SELECT * FROM received_sheets WHERE batch_id = ? ORDER BY page_number
        ''', (batch_id,))
        return tuple(_sheet(row) for row in rows)

    def record_sheet(self, record: SheetRecord) -> None:
        self.connection.execute('''
            INSERT INTO received_sheets (batch_id, sheet_id, page_number, first_result) VALUES (?, ?, ?, ?)
        ''', (record.batch_id, record.sheet_id, record.page_number, json.dumps(record.first_result)))

    def find_batch_delivery(self, batch_id: int) -> DeliverySnapshot | None:
        return _delivery(self.connection.execute('SELECT * FROM deliveries WHERE batch_id = ?',
                                                 (batch_id,)).fetchone())

    def write_delivery(self, batch_id: int, edition_id: int, pages: tuple[dict, ...]) -> DeliverySnapshot:
        cursor = self.connection.execute('''
            INSERT INTO deliveries (batch_id, edition_id, pages) VALUES (?, ?, ?)
        ''', (batch_id, edition_id, json.dumps(pages)))
        return DeliverySnapshot(cursor.lastrowid, batch_id, edition_id, pages)

    def read_delivery(self, delivery_id: int | str) -> DeliverySnapshot | None:
        return _delivery(self.connection.execute('SELECT * FROM deliveries WHERE id = ?',
                                                 (str(delivery_id),)).fetchone())
