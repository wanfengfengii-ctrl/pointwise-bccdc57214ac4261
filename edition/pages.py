from dataclasses import asdict, dataclass

from layout.pagination import ProofPage


@dataclass(frozen=True, slots=True)
class FrozenLine:
    section_id: str
    section_title: str
    source_line: int
    text: str


@dataclass(frozen=True, slots=True)
class FrozenPage:
    page_number: int
    lines: tuple[FrozenLine, ...]

    @property
    def text(self) -> str:
        return '\n'.join(line.text for line in self.lines)

    def to_data(self) -> dict:
        return {'page_number': self.page_number, 'text': self.text,
                'lines': [asdict(line) for line in self.lines]}

    @classmethod
    def from_data(cls, value: dict) -> 'FrozenPage':
        lines = tuple(FrozenLine(**line) for line in value['lines'])
        return cls(value['page_number'], lines)


def freeze_pages(pages: tuple[ProofPage, ...]) -> tuple[FrozenPage, ...]:
    return tuple(
        FrozenPage(page.page_number, tuple(
            FrozenLine(line.section_id, line.section_title, line.source_line, line.text)
            for line in page.lines
        ))
        for page in pages
    )
