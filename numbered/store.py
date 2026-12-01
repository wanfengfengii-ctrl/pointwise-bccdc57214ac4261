import json
import sqlite3
from dataclasses import dataclass

# 本工程实现的出签方式：首签随编号册投印，正式交件按签上的号码依次办理。
MODE = 'with_copy'
SEAL_SUPPLY = 'seal'


@dataclass(frozen=True, slots=True)
class NumberedCopy:
    batch_id: int
    edition_id: int
    formal_number: int


@dataclass(frozen=True, slots=True)
class NumberedPaper:
    paper_id: int
    batch_id: int
    kind: str
    page_number: int | None
    sheet_id: str
    formal_number: int | None
    state: str

    @property
    def active(self) -> bool:
        return self.state == 'active'


def create_numbered_schema(connection: sqlite3.Connection) -> None:
    connection.execute('''
        CREATE TABLE IF NOT EXISTS numbered_sequences (
            edition_id INTEGER PRIMARY KEY REFERENCES editions (id),
            mode TEXT NOT NULL CHECK (mode IN ('with_copy', 'after_count'))
        )
    ''')
    connection.execute('''
        CREATE TABLE IF NOT EXISTS numbered_copies (
            batch_id INTEGER PRIMARY KEY REFERENCES press_jobs (id),
            edition_id INTEGER NOT NULL REFERENCES editions (id),
            formal_number INTEGER NOT NULL CHECK (formal_number > 0),
            UNIQUE (edition_id, formal_number)
        )
    ''')
    connection.execute('''
        CREATE TABLE IF NOT EXISTS numbered_papers (
            id INTEGER PRIMARY KEY,
            batch_id INTEGER NOT NULL REFERENCES numbered_copies (batch_id),
            kind TEXT NOT NULL CHECK (kind IN ('body', 'seal')),
            page_number INTEGER,
            sheet_id TEXT NOT NULL,
            formal_number INTEGER,
            state TEXT NOT NULL CHECK (state IN ('active', 'spoiled', 'replaced')),
            UNIQUE (batch_id, sheet_id),
            CHECK ((kind = 'body' AND page_number IS NOT NULL AND formal_number IS NULL)
                   OR (kind = 'seal' AND page_number IS NULL AND formal_number IS NOT NULL))
        )
    ''')
    connection.execute('''
        CREATE TABLE IF NOT EXISTS numbered_receipts (
            batch_id INTEGER NOT NULL REFERENCES numbered_copies (batch_id),
            sheet_id TEXT NOT NULL,
            first_result TEXT NOT NULL,
            PRIMARY KEY (batch_id, sheet_id)
        )
    ''')
    connection.execute('''
        CREATE TABLE IF NOT EXISTS numbered_deliveries (
            edition_id INTEGER NOT NULL REFERENCES editions (id),
            formal_number INTEGER NOT NULL CHECK (formal_number > 0),
            batch_id INTEGER NOT NULL UNIQUE REFERENCES numbered_copies (batch_id),
            record TEXT NOT NULL,
            PRIMARY KEY (edition_id, formal_number)
        )
    ''')


def _copy(row: sqlite3.Row | None) -> NumberedCopy | None:
    if row is None:
        return None
    return NumberedCopy(row['batch_id'], row['edition_id'], row['formal_number'])


def _paper(row: sqlite3.Row | None) -> NumberedPaper | None:
    if row is None:
        return None
    return NumberedPaper(row['id'], row['batch_id'], row['kind'], row['page_number'],
                         row['sheet_id'], row['formal_number'], row['state'])


class NumberedStore:
    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection

    def find_sequence(self, edition_id: int | str) -> dict | None:
        row = self.connection.execute('''
            SELECT * FROM numbered_sequences WHERE edition_id = ?
        ''', (str(edition_id),)).fetchone()
        return None if row is None else {'edition_id': row['edition_id'], 'mode': row['mode']}

    def open_sequence(self, edition_id: int, mode: str = MODE) -> None:
        self.connection.execute('''
            INSERT INTO numbered_sequences (edition_id, mode) VALUES (?, ?)
        ''', (edition_id, mode))

    def next_formal_number(self, edition_id: int) -> int:
        row = self.connection.execute('''
            SELECT COALESCE(MAX(formal_number), 0) + 1 AS next_number
            FROM numbered_copies WHERE edition_id = ?
        ''', (edition_id,)).fetchone()
        return row['next_number']

    def add_copy(self, batch_id: int, edition_id: int, formal_number: int) -> None:
        self.connection.execute('''
            INSERT INTO numbered_copies (batch_id, edition_id, formal_number) VALUES (?, ?, ?)
        ''', (batch_id, edition_id, formal_number))

    def find_copy(self, batch_id: int | str) -> NumberedCopy | None:
        return _copy(self.connection.execute('''
            SELECT * FROM numbered_copies WHERE batch_id = ?
        ''', (str(batch_id),)).fetchone())

    def list_copies(self, edition_id: int | str) -> tuple[NumberedCopy, ...]:
        rows = self.connection.execute('''
            SELECT * FROM numbered_copies WHERE edition_id = ? ORDER BY formal_number
        ''', (str(edition_id),))
        return tuple(_copy(row) for row in rows)

    def add_paper(self, batch_id: int, kind: str, page_number: int | None, sheet_id: str,
                  formal_number: int | None, state: str = 'active') -> None:
        self.connection.execute('''
            INSERT INTO numbered_papers (batch_id, kind, page_number, sheet_id, formal_number, state)
            VALUES (?, ?, ?, ?, ?, ?)
        ''', (batch_id, kind, page_number, sheet_id, formal_number, state))

    def list_papers(self, batch_id: int | str) -> tuple[NumberedPaper, ...]:
        rows = self.connection.execute('''
            SELECT * FROM numbered_papers WHERE batch_id = ? ORDER BY id
        ''', (str(batch_id),))
        return tuple(_paper(row) for row in rows)

    def find_paper(self, batch_id: int | str, sheet_id: str) -> NumberedPaper | None:
        return _paper(self.connection.execute('''
            SELECT * FROM numbered_papers WHERE batch_id = ? AND sheet_id = ?
        ''', (str(batch_id), sheet_id)).fetchone())

    def find_paper_anywhere(self, sheet_id: str) -> NumberedPaper | None:
        return _paper(self.connection.execute('''
            SELECT * FROM numbered_papers WHERE sheet_id = ? ORDER BY id LIMIT 1
        ''', (sheet_id,)).fetchone())

    def set_paper_state(self, paper_id: int, state: str) -> None:
        cursor = self.connection.execute('''
            UPDATE numbered_papers SET state = ? WHERE id = ?
        ''', (state, paper_id))
        if cursor.rowcount != 1:
            raise RuntimeError('编号册用纸记录不在预期状态。')

    def find_receipt(self, batch_id: int | str, sheet_id: str) -> dict | None:
        row = self.connection.execute('''
            SELECT first_result FROM numbered_receipts WHERE batch_id = ? AND sheet_id = ?
        ''', (str(batch_id), sheet_id)).fetchone()
        return None if row is None else json.loads(row['first_result'])

    def record_receipt(self, batch_id: int, sheet_id: str, first_result: dict) -> None:
        self.connection.execute('''
            INSERT INTO numbered_receipts (batch_id, sheet_id, first_result) VALUES (?, ?, ?)
        ''', (batch_id, sheet_id, json.dumps(first_result)))

    def received_sheet_ids(self, batch_id: int | str) -> frozenset[str]:
        rows = self.connection.execute('''
            SELECT sheet_id FROM numbered_receipts WHERE batch_id = ?
        ''', (str(batch_id),))
        return frozenset(row['sheet_id'] for row in rows)

    def write_delivery(self, edition_id: int, formal_number: int, batch_id: int, record: dict) -> None:
        self.connection.execute('''
            INSERT INTO numbered_deliveries (edition_id, formal_number, batch_id, record)
            VALUES (?, ?, ?, ?)
        ''', (edition_id, formal_number, batch_id, json.dumps(record)))

    def find_delivery_by_copy(self, batch_id: int | str) -> dict | None:
        row = self.connection.execute('''
            SELECT record FROM numbered_deliveries WHERE batch_id = ?
        ''', (str(batch_id),)).fetchone()
        return None if row is None else json.loads(row['record'])

    def find_delivery(self, edition_id: int | str, formal_number: int | str) -> dict | None:
        row = self.connection.execute('''
            SELECT record FROM numbered_deliveries WHERE edition_id = ? AND formal_number = ?
        ''', (str(edition_id), str(formal_number))).fetchone()
        return None if row is None else json.loads(row['record'])

    def delivered_numbers(self, edition_id: int | str) -> frozenset[int]:
        rows = self.connection.execute('''
            SELECT formal_number FROM numbered_deliveries WHERE edition_id = ?
        ''', (str(edition_id),))
        return frozenset(row['formal_number'] for row in rows)
