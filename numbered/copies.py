import sqlite3

from edition.store import EditionStore
from numbered.store import MODE, SEAL_SUPPLY, NumberedCopy, NumberedPaper, NumberedStore
from press.device import DeviceFailure, DevicePage, DeviceReply, DeviceRequest, DeviceRig
from press.jobs import job_read, print_job
from press.receipts import InvalidReceipt
from press.store import PrintJob


class NumberedSequenceNotFound(LookupError):
    pass


class NumberedCopyNotFound(LookupError):
    pass


class NumberedDeliveryNotFound(LookupError):
    pass


class SequenceNotOpen(Exception):
    pass


class NumberedConflict(Exception):
    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def seal_text(formal_number: int, batch_id: int) -> str:
    return f'正式件号 {formal_number}\n原批号 {batch_id}'


def _single_sheet(reply: DeviceReply, page_number: int) -> str:
    if not isinstance(reply, DeviceReply) or not isinstance(reply.entries, (tuple, list)):
        raise InvalidReceipt('设备回包缺少原纸清单。')
    if len(reply.entries) != 1:
        raise InvalidReceipt('重出回包须恰好一张原纸。')
    number, sheet_id = reply.entries[0]
    if number != page_number or not isinstance(sheet_id, str) or not sheet_id.strip():
        raise InvalidReceipt('重出回包页次或原纸号无效。')
    return sheet_id


def _print_seal(device: DeviceRig, formal_number: int, batch_id: int) -> str | None:
    request = DeviceRequest((DevicePage(1, seal_text(formal_number, batch_id)),), SEAL_SUPPLY)
    try:
        return _single_sheet(device.submit(request), 1)
    except (DeviceFailure, InvalidReceipt):
        return None


def _require_copy(connection: sqlite3.Connection, batch_id: int | str):
    job = job_read(connection, batch_id)
    store = NumberedStore(connection)
    copy = store.find_copy(job.batch_id)
    if copy is None:
        raise NumberedCopyNotFound('该批不是编号册。')
    return job, copy, store


def _gather(connection: sqlite3.Connection, job: PrintJob, copy: NumberedCopy,
            store: NumberedStore) -> dict:
    papers = store.list_papers(copy.batch_id)
    received = store.received_sheet_ids(copy.batch_id)
    by_page: dict[int, NumberedPaper] = {}
    seal = None
    pending = []
    for paper in papers:
        if paper.state == 'spoiled':
            pending.append(paper.sheet_id)
        if not paper.active:
            continue
        if paper.kind == 'body':
            by_page[paper.page_number] = paper
        else:
            seal = paper
    missing = [number for number in job.plan.expected_pages
               if number not in by_page or by_page[number].sheet_id not in received]
    seal_received = seal is not None and seal.sheet_id in received
    delivery = store.find_delivery_by_copy(copy.batch_id)
    delivered_numbers = store.delivered_numbers(copy.edition_id)
    turn = all(number in delivered_numbers for number in range(1, copy.formal_number))
    confirmed = job.status == 'confirmed'
    if not confirmed:
        blocking = ['unconfirmed_batch']
    elif delivery is not None:
        blocking = ['delivered']
    else:
        blocking = (['missing_pages'] if missing else []) + ([] if seal_received else ['seal_missing']) \
            + ([] if turn else ['out_of_turn'])
    ready = confirmed and delivery is None and not missing and seal_received and turn
    return {'by_page': by_page, 'seal': seal, 'received': received, 'missing_pages': missing,
            'seal_received': seal_received, 'pending_replacements': pending, 'delivery': delivery,
            'turn': turn, 'ready': ready, 'blocking': blocking}


def _seal_data(state: dict) -> dict | None:
    seal = state['seal']
    if seal is None:
        return None
    return {'sheet_id': seal.sheet_id, 'received': state['seal_received']}


def copy_status(connection: sqlite3.Connection, batch_id: int | str) -> dict:
    job, copy, store = _require_copy(connection, batch_id)
    state = _gather(connection, job, copy, store)
    by_page = state['by_page']
    received = state['received']
    return {'batch_id': job.batch_id, 'edition_id': copy.edition_id, 'job_status': job.status,
            'numbered': True, 'mode': MODE, 'formal_number': copy.formal_number,
            'expected_pages': list(job.plan.expected_pages), 'seal': _seal_data(state),
            'received': [{'page_number': number, 'sheet_id': by_page[number].sheet_id,
                          'device_task_id': job.device_task_id}
                         for number in job.plan.expected_pages
                         if number in by_page and by_page[number].sheet_id in received],
            'missing_pages': list(state['missing_pages']),
            'pending_replacements': list(state['pending_replacements']),
            'ready': state['ready'], 'blocking': list(state['blocking']),
            'delivery_id': None, 'delivery': state['delivery']}


def _copy_summary(connection: sqlite3.Connection, store: NumberedStore, copy: NumberedCopy) -> dict:
    job = job_read(connection, copy.batch_id)
    state = _gather(connection, job, copy, store)
    return {'batch_id': copy.batch_id, 'formal_number': copy.formal_number, 'job_status': job.status,
            'seal': _seal_data(state), 'missing_pages': list(state['missing_pages']),
            'ready': state['ready'], 'blocking': list(state['blocking']),
            'pending_replacements': list(state['pending_replacements']),
            'delivered': state['delivery'] is not None}


def sequence_status(connection: sqlite3.Connection, edition_id: int | str) -> dict:
    edition = EditionStore(connection).read_edition(edition_id)
    store = NumberedStore(connection)
    sequence = store.find_sequence(edition.edition_id)
    if sequence is None:
        raise NumberedSequenceNotFound('找不到该编号序列。')
    copies = [_copy_summary(connection, store, copy) for copy in store.list_copies(edition.edition_id)]
    return {'edition_id': edition.edition_id, 'mode': sequence['mode'], 'copies': copies}


def open_sequence(connection: sqlite3.Connection, edition_id: int | str) -> tuple[dict, bool]:
    edition = EditionStore(connection).read_edition(edition_id)
    store = NumberedStore(connection)
    with connection:
        connection.execute('BEGIN IMMEDIATE')
        created = store.find_sequence(edition.edition_id) is None
        if created:
            store.open_sequence(edition.edition_id)
    return sequence_status(connection, edition.edition_id), created


def print_numbered(connection: sqlite3.Connection, device: DeviceRig, edition_id: int | str) -> PrintJob:
    edition = EditionStore(connection).read_edition(edition_id)
    store = NumberedStore(connection)
    with connection:
        connection.execute('BEGIN IMMEDIATE')
        if store.find_sequence(edition.edition_id) is None:
            raise SequenceNotOpen('该印样尚未开办编号序列。')
    job = print_job(connection, device, edition.edition_id)
    with connection:
        connection.execute('BEGIN IMMEDIATE')
        formal_number = store.next_formal_number(edition.edition_id)
        store.add_copy(job.batch_id, edition.edition_id, formal_number)
    if job.status != 'confirmed':
        return job
    seal_sheet = _print_seal(device, formal_number, job.batch_id)
    with connection:
        connection.execute('BEGIN IMMEDIATE')
        for entry in job.manifest:
            store.add_paper(job.batch_id, 'body', entry.page_number, entry.sheet_id, None)
        if seal_sheet is not None:
            store.add_paper(job.batch_id, 'seal', None, seal_sheet, formal_number)
    return job_read(connection, job.batch_id)


def receive_numbered_sheet(connection: sqlite3.Connection, batch_id: int | str, sheet_id: str) -> dict:
    with connection:
        connection.execute('BEGIN IMMEDIATE')
        job, copy, store = _require_copy(connection, batch_id)
        if job.status != 'confirmed':
            raise NumberedConflict('unconfirmed_batch', '该批没有已确认的原纸清单。')
        paper = store.find_paper(copy.batch_id, sheet_id)
        if paper is None:
            if store.find_paper_anywhere(sheet_id) is not None:
                raise NumberedConflict('foreign_sheet', '该纸属于其他编号册，不能点收。')
            raise NumberedConflict('unknown_sheet', '原纸号不在本册清单中。')
        if not paper.active:
            raise NumberedConflict('spoiled_sheet', '该纸已作废，不能点收。')
        earlier = store.find_receipt(copy.batch_id, sheet_id)
        if earlier is not None:
            return earlier
        state = _gather(connection, job, copy, store)
        received = state['received'] | {sheet_id}
        by_page = state['by_page']
        missing = [number for number in job.plan.expected_pages
                   if number not in by_page or by_page[number].sheet_id not in received]
        seal = state['seal']
        seal_received = seal is not None and seal.sheet_id in received
        ready = (state['delivery'] is None and not missing and seal_received and state['turn'])
        result = {'batch_id': copy.batch_id, 'sheet_id': sheet_id, 'kind': paper.kind,
                  'page_number': paper.page_number, 'formal_number': copy.formal_number,
                  'missing_pages': missing, 'seal_received': seal_received, 'ready': ready}
        store.record_receipt(copy.batch_id, sheet_id, result)
        return result


def _require_paper(store: NumberedStore, copy: NumberedCopy, sheet_id: str) -> NumberedPaper:
    paper = store.find_paper(copy.batch_id, sheet_id)
    if paper is None:
        if store.find_paper_anywhere(sheet_id) is not None:
            raise NumberedConflict('foreign_sheet', '该纸属于其他编号册。')
        raise NumberedConflict('unknown_sheet', '原纸号不在本册清单中。')
    return paper


def spoil_sheet(connection: sqlite3.Connection, batch_id: int | str, sheet_id: str) -> dict:
    with connection:
        connection.execute('BEGIN IMMEDIATE')
        job, copy, store = _require_copy(connection, batch_id)
        if store.find_delivery_by_copy(copy.batch_id) is not None:
            raise NumberedConflict('delivery_closed', '本册已交出，不能换纸。')
        paper = _require_paper(store, copy, sheet_id)
        if not paper.active:
            raise NumberedConflict('spoiled_sheet', '该纸已作废。')
        store.set_paper_state(paper.paper_id, 'spoiled')
        state = _gather(connection, job, copy, store)
        return {'batch_id': copy.batch_id, 'sheet_id': sheet_id, 'kind': paper.kind,
                'page_number': paper.page_number, 'spoiled': True,
                'pending_replacements': list(state['pending_replacements'])}


def reprint_sheet(connection: sqlite3.Connection, device: DeviceRig, batch_id: int | str,
                  sheet_id: str) -> dict:
    with connection:
        connection.execute('BEGIN IMMEDIATE')
        job, copy, store = _require_copy(connection, batch_id)
        if store.find_delivery_by_copy(copy.batch_id) is not None:
            raise NumberedConflict('delivery_closed', '本册已交出，不能换纸。')
        paper = _require_paper(store, copy, sheet_id)
        if paper.state == 'replaced':
            raise NumberedConflict('already_replaced', '该纸已重出。')
        if paper.state != 'spoiled':
            raise NumberedConflict('not_spoiled', '该纸未报废，无需重出。')
    if paper.kind == 'seal':
        page_number, text, pack = 1, seal_text(copy.formal_number, copy.batch_id), SEAL_SUPPLY
    else:
        frozen = next(page for page in job.plan.pages if page.page_number == paper.page_number)
        page_number, text, pack = paper.page_number, frozen.text, 'default'
    try:
        new_sheet_id = _single_sheet(device.submit(DeviceRequest((DevicePage(page_number, text),), pack)),
                                     page_number)
    except DeviceFailure as exc:
        raise NumberedConflict('device_failure', f'台架重出失败：{exc.reason}。') from exc
    except InvalidReceipt as exc:
        raise NumberedConflict('device_failure', '台架重出回包无效。') from exc
    with connection:
        connection.execute('BEGIN IMMEDIATE')
        current = store.find_paper(copy.batch_id, sheet_id)
        if current is None or current.state != 'spoiled':
            raise NumberedConflict('not_spoiled', '该纸未报废，无需重出。')
        store.set_paper_state(current.paper_id, 'replaced')
        store.add_paper(copy.batch_id, paper.kind, paper.page_number, new_sheet_id,
                        copy.formal_number if paper.kind == 'seal' else None)
    return {'batch_id': copy.batch_id, 'sheet_id': new_sheet_id, 'replaces': sheet_id,
            'kind': paper.kind, 'page_number': paper.page_number,
            'formal_number': copy.formal_number if paper.kind == 'seal' else None}


def deliver_numbered(connection: sqlite3.Connection, batch_id: int | str) -> dict:
    with connection:
        connection.execute('BEGIN IMMEDIATE')
        job, copy, store = _require_copy(connection, batch_id)
        earlier = store.find_delivery_by_copy(copy.batch_id)
        if earlier is not None:
            return earlier
        if job.status != 'confirmed':
            raise NumberedConflict('unconfirmed_batch', '该批没有已确认的原纸清单。')
        state = _gather(connection, job, copy, store)
        if state['missing_pages']:
            raise NumberedConflict('missing_pages', '尚有欠页，不能交件。',
                                   {'missing_pages': list(state['missing_pages'])})
        if not state['seal_received']:
            raise NumberedConflict('seal_missing', '封签尚未点收，不能交件。')
        if not state['turn']:
            raise NumberedConflict('out_of_turn', '前序正式件尚未交出，不能越号交件。')
        by_page = state['by_page']
        received = state['received']
        record = {'formal_number': copy.formal_number, 'edition_id': copy.edition_id,
                  'batch_id': copy.batch_id, 'seal_sheet_id': state['seal'].sheet_id,
                  'pages': [{**page.to_data(), 'sheet_id': by_page[page.page_number].sheet_id,
                             'device_task_id': job.device_task_id}
                            for page in job.plan.pages
                            if by_page[page.page_number].sheet_id in received]}
        store.write_delivery(copy.edition_id, copy.formal_number, copy.batch_id, record)
        return record


def read_numbered_delivery(connection: sqlite3.Connection, edition_id: int | str,
                           formal_number: int | str) -> dict:
    edition = EditionStore(connection).read_edition(edition_id)
    store = NumberedStore(connection)
    if store.find_sequence(edition.edition_id) is None:
        raise NumberedSequenceNotFound('找不到该编号序列。')
    record = store.find_delivery(edition.edition_id, formal_number)
    if record is None:
        raise NumberedDeliveryNotFound('找不到该正式件。')
    return record


def request_seal(connection: sqlite3.Connection, batch_id: int | str) -> dict:
    _require_copy(connection, batch_id)
    raise NumberedConflict('seal_with_copy', '本序列随册出签，首签已随册投印。')
