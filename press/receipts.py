from dataclasses import dataclass

from press.device import DeviceReply
from press.dispatch import PrintPlan


class InvalidReceipt(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class ReceiptEntry:
    page_number: int
    sheet_id: str


@dataclass(frozen=True, slots=True)
class ConfirmedReceipt:
    task_id: str
    entries: tuple[ReceiptEntry, ...]


def parse_receipt(plan: PrintPlan, reply: DeviceReply) -> ConfirmedReceipt:
    if not isinstance(reply, DeviceReply) or not isinstance(reply.task_id, str) or not reply.task_id.strip():
        raise InvalidReceipt('设备回包缺少原任务号。')
    if not isinstance(reply.entries, (tuple, list)):
        raise InvalidReceipt('设备回包缺少原纸清单。')
    expected = set(plan.expected_pages)
    by_page: dict[int, ReceiptEntry] = {}
    paper_ids: set[str] = set()
    for item in reply.entries:
        if not isinstance(item, (tuple, list)) or len(item) != 2:
            raise InvalidReceipt('无效原纸清单条目。')
        number, sheet_id = item
        if type(number) is not int or number not in expected or number in by_page:
            raise InvalidReceipt('回包页次重复或超出冻结印样。')
        if not isinstance(sheet_id, str) or not sheet_id.strip() or sheet_id in paper_ids:
            raise InvalidReceipt('回包原纸号缺失或重复。')
        by_page[number] = ReceiptEntry(number, sheet_id)
        paper_ids.add(sheet_id)
    if expected != by_page.keys():
        raise InvalidReceipt('回包未覆盖所有冻结页次。')
    return ConfirmedReceipt(reply.task_id, tuple(by_page[number] for number in plan.expected_pages))
