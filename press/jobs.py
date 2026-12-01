import sqlite3

from edition.store import EditionStore
from press.device import DeviceFailure, DeviceRig
from press.dispatch import build_print_plan, send_request
from press.receipts import InvalidReceipt, parse_receipt
from press.store import JobStore, PrintJob


def print_job(connection: sqlite3.Connection, device: DeviceRig, edition_id: int | str) -> PrintJob:
    edition = EditionStore(connection).read_edition(edition_id)
    plan = build_print_plan(edition)
    store = JobStore(connection)
    batch_id = store.record_request(plan)
    try:
        receipt = parse_receipt(plan, send_request(device, plan))
    except DeviceFailure as exc:
        store.record_unconfirmed(batch_id, exc.reason)
    except InvalidReceipt:
        store.record_unconfirmed(batch_id, 'invalid_receipt')
    else:
        store.confirm_job(batch_id, receipt)
    return store.read_job(batch_id)


def job_read(connection: sqlite3.Connection, batch_id: int | str) -> PrintJob:
    return JobStore(connection).read_job(batch_id)
