from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class SourceLine:
    number: int
    text: str


@dataclass(frozen=True, slots=True)
class Section:
    section_id: str
    title: str
    text: str
    lines: tuple[SourceLine, ...]


@dataclass(frozen=True, slots=True)
class Manuscript:
    sections: tuple[Section, ...]

    def to_data(self) -> list[dict[str, str]]:
        return [{'title': section.title, 'text': section.text} for section in self.sections]


def normalize_newlines(text: str) -> str:
    return text.replace('\r\n', '\n').replace('\r', '\n')


def build_manuscript(sections: object) -> Manuscript:
    if not isinstance(sections, list):
        raise ValueError('栏目须按顺序提交为数组。')
    result = []
    for index, raw in enumerate(sections, start=1):
        if not isinstance(raw, dict):
            raise ValueError(f'第 {index} 栏缺少标题与正文。')
        title, text = raw.get('title'), raw.get('text')
        if not isinstance(title, str) or not title.strip() or '\n' in normalize_newlines(title):
            raise ValueError(f'第 {index} 栏须填写单行标题。')
        if not isinstance(text, str):
            raise ValueError(f'第 {index} 栏正文须为文字。')
        try:
            title.encode('utf-8')
            text.encode('utf-8')
        except UnicodeEncodeError as exc:
            raise ValueError(f'第 {index} 栏含有无效的 Unicode 字符。') from exc
        text = normalize_newlines(text).rstrip('\n')
        lines = tuple(SourceLine(number, line)
                      for number, line in enumerate(text.split('\n'), start=1) if line != '')
        result.append(Section(f's{index}', title, text, lines))
    return Manuscript(tuple(result))
