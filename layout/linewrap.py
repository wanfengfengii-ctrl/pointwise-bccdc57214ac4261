from dataclasses import dataclass

from layout.manuscript import Section, SourceLine


@dataclass(frozen=True, slots=True)
class DisplayLine:
    section_id: str
    section_title: str
    source_line: int
    text: str


def wrap_source_line(section: Section, source: SourceLine, width: int) -> tuple[DisplayLine, ...]:
    return tuple(
        DisplayLine(section.section_id, section.title, source.number, source.text[start:start + width])
        for start in range(0, len(source.text), width)
    )
