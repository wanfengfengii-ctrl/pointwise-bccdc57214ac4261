import sqlite3

from press.jobs import job_read
from receiving.reconcile import reconcile_pages
from receiving.store import ReceivingStore, SheetRecord


class BatchSheetConflict(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def receive_sheet(connection: sqlite3.Connection, batch_id: int | str, sheet_id: str) -> dict:
    with connection:
        connection.execute('BEGIN IMMEDIATE')
        job = job_read(connection, batch_id)
        if job.status != 'confirmed':
            raise BatchSheetConflict('unconfirmed_batch', '该批没有已确认的原纸清单。')
        store = ReceivingStore(connection)
        earlier = store.get_sheet(job.batch_id, sheet_id)
        if earlier is not None:
            return earlier.first_result
        entry = next((row for row in job.manifest if row.sheet_id == sheet_id), None)
        if entry is None:
            raise BatchSheetConflict('wrong_batch_sheet', '原纸号不在该批清单中。')
        seen = {row.page_number for row in store.list_sheets(job.batch_id)}
        seen.add(entry.page_number)
        current = reconcile_pages(job.plan.expected_pages, seen)
        result = {'batch_id': job.batch_id, 'sheet_id': sheet_id, 'page_number': entry.page_number,
                  'missing_pages': list(current.missing_pages), 'ready': current.ready}
        store.record_sheet(SheetRecord(job.batch_id, sheet_id, entry.page_number, result))
        return result
