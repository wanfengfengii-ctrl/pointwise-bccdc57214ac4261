from dataclasses import dataclass
from typing import Iterable


@dataclass(frozen=True, slots=True)
class Reconciliation:
    missing_pages: tuple[int, ...]

    @property
    def ready(self) -> bool:
        return not self.missing_pages


def reconcile_pages(expected_pages: Iterable[int], received_pages: Iterable[int]) -> Reconciliation:
    seen = set(received_pages)
    return Reconciliation(tuple(number for number in expected_pages if number not in seen))
