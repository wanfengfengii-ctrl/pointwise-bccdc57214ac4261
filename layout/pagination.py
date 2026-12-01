from dataclasses import dataclass
from typing import Iterable

from layout.linewrap import DisplayLine


@dataclass(frozen=True, slots=True)
class ProofPage:
    page_number: int
    lines: tuple[DisplayLine, ...]

    @property
    def text(self) -> str:
        return '\n'.join(line.text for line in self.lines)


def paginate(lines: Iterable[DisplayLine], height: int) -> tuple[ProofPage, ...]:
    pages = []
    current = []
    for line in lines:
        current.append(line)
        if len(current) == height:
            pages.append(ProofPage(len(pages) + 1, tuple(current)))
            current.clear()
    if current:
        pages.append(ProofPage(len(pages) + 1, tuple(current)))
    return tuple(pages)
