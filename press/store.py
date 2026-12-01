import json
import sqlite3
from dataclasses import asdict, dataclass

from press.dispatch import PrintPlan
from press.receipts import ConfirmedReceipt, ReceiptEntry


class JobNotFound(LookupError):
    pass


@dataclass(frozen=True, slots=True)
class PrintJob:
    batch_id: int
    status: str
    plan: PrintPlan
    device_task_id: str | None
    manifest: tuple[ReceiptEntry, ...]
    reason: str | None

    def to_data(self) -> dict:
        return {'batch_id': self.batch_id, 'edition_id': self.plan.edition_id, 'status': self.status,
                'device_task_id': self.device_task_id, 'manifest': [asdict(entry) for entry in self.manifest],
                'reason': self.reason, 'expected_pages': list(self.plan.expected_pages),
                'request': self.plan.to_data()}


def create_job_schema(connection: sqlite3.Connection) -> None:
    connection.execute('''
        CREATE TABLE IF NOT EXISTS press_jobs (
            id INTEGER PRIMARY KEY,
            edition_id INTEGER NOT NULL REFERENCES editions (id),
            request TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('pending', 'confirmed', 'unconfirmed')),
            device_task_id TEXT UNIQUE,
            manifest TEXT,
            reason TEXT,
            CHECK ((status = 'confirmed' AND device_task_id IS NOT NULL AND manifest IS NOT NULL)
                   OR (status <> 'confirmed' AND device_task_id IS NULL AND manifest IS NULL)),
            CHECK ((status = 'unconfirmed') = (reason IS NOT NULL))
        )
    ''')


class JobStore:
    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection

    def record_request(self, plan: PrintPlan) -> int:
        with self.connection:
            self.connection.execute('BEGIN IMMEDIATE')
            cursor = self.connection.execute('''
                INSERT INTO press_jobs (edition_id, request, status) VALUES (?, ?, 'pending')
            ''', (plan.edition_id, json.dumps(plan.to_data())))
            return cursor.lastrowid

    def confirm_job(self, batch_id: int, receipt: ConfirmedReceipt) -> None:
        encoded = json.dumps([asdict(entry) for entry in receipt.entries])
        with self.connection:
            self.connection.execute('BEGIN IMMEDIATE')
            cursor = self.connection.execute('''
                UPDATE press_jobs SET status = 'confirmed', device_task_id = ?, manifest = ?
                WHERE id = ? AND status = 'pending'
            ''', (receipt.task_id, encoded, batch_id))
            if cursor.rowcount != 1:
                raise RuntimeError('投印批不在待确认状态。')

    def record_unconfirmed(self, batch_id: int, reason: str) -> None:
        with self.connection:
            self.connection.execute('BEGIN IMMEDIATE')
            cursor = self.connection.execute('''
                UPDATE press_jobs SET status = 'unconfirmed', reason = ?
                WHERE id = ? AND status = 'pending'
            ''', (reason, batch_id))
            if cursor.rowcount != 1:
                raise RuntimeError('投印批不在待确认状态。')

    def read_job(self, batch_id: int | str) -> PrintJob:
        row = self.connection.execute('SELECT * FROM press_jobs WHERE id = ?', (str(batch_id),)).fetchone()
        if row is None:
            raise JobNotFound('找不到该投印批。')
        plan = PrintPlan.from_data(json.loads(row['request']))
        manifest = tuple(ReceiptEntry(**entry) for entry in json.loads(row['manifest'] or '[]'))
        return PrintJob(row['id'], row['status'], plan, row['device_task_id'], manifest, row['reason'])
