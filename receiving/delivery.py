import sqlite3

from press.jobs import job_read
from receiving.reconcile import reconcile_pages
from receiving.store import DeliverySnapshot, ReceivingStore


class DeliveryIncomplete(Exception):
    def __init__(self, missing_pages: tuple[int, ...]):
        super().__init__('尚有欠页，不能交件。')
        self.missing_pages = missing_pages


def delivery_status(connection: sqlite3.Connection, batch_id: int | str) -> dict:
    with connection:
        connection.execute('BEGIN')
        job = job_read(connection, batch_id)
        store = ReceivingStore(connection)
        received = store.list_sheets(job.batch_id)
        saved = store.find_batch_delivery(job.batch_id)
        current = reconcile_pages(job.plan.expected_pages, (row.page_number for row in received))
        ready = job.status == 'confirmed' and current.ready
        return {'batch_id': job.batch_id, 'edition_id': job.plan.edition_id, 'job_status': job.status,
                'expected_pages': list(job.plan.expected_pages), 'missing_pages': list(current.missing_pages),
                'ready': ready, 'delivery_id': saved.delivery_id if saved else None,
                'received': [{'page_number': row.page_number, 'sheet_id': row.sheet_id,
                              'device_task_id': job.device_task_id} for row in received]}


def deliver_job(connection: sqlite3.Connection, batch_id: int | str) -> DeliverySnapshot:
    with connection:
        connection.execute('BEGIN IMMEDIATE')
        job = job_read(connection, batch_id)
        store = ReceivingStore(connection)
        earlier = store.find_batch_delivery(job.batch_id)
        if earlier is not None:
            return earlier
        by_page = {row.page_number: row for row in store.list_sheets(job.batch_id)}
        current = reconcile_pages(job.plan.expected_pages, by_page)
        if job.status != 'confirmed' or not current.ready:
            raise DeliveryIncomplete(current.missing_pages)
        pages = tuple(
            {**page.to_data(), 'sheet_id': by_page[page.page_number].sheet_id,
             'device_task_id': job.device_task_id}
            for page in job.plan.pages
        )
        return store.write_delivery(job.batch_id, job.plan.edition_id, pages)
