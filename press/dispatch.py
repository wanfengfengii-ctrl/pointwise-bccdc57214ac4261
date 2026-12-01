from dataclasses import dataclass

from edition.pages import FrozenPage
from edition.store import FrozenEdition
from press.device import DevicePage, DeviceReply, DeviceRequest, DeviceRig


class InvalidPrintPlan(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class PrintPlan:
    edition_id: int
    pages: tuple[FrozenPage, ...]

    @property
    def expected_pages(self) -> tuple[int, ...]:
        return tuple(page.page_number for page in self.pages)

    def to_data(self) -> dict:
        return {'edition_id': self.edition_id, 'pages': [page.to_data() for page in self.pages]}

    @classmethod
    def from_data(cls, data: dict) -> 'PrintPlan':
        return cls(data['edition_id'], tuple(FrozenPage.from_data(page) for page in data['pages']))


def build_print_plan(edition: FrozenEdition) -> PrintPlan:
    plan = PrintPlan(edition.edition_id, edition.pages)
    if not plan.pages or plan.expected_pages != tuple(range(1, len(plan.pages) + 1)):
        raise InvalidPrintPlan('冻结印样的页次必须完整且连续。')
    return plan


def send_request(device: DeviceRig, plan: PrintPlan) -> DeviceReply:
    pages = tuple(DevicePage(page.page_number, page.text) for page in plan.pages)
    return device.submit(DeviceRequest(pages))
