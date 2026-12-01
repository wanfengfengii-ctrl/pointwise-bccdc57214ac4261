import sqlite3
from dataclasses import asdict, dataclass
from html import escape
from urllib.parse import quote

from layout.drafts import Draft, DraftStore
from layout.manuscript import normalize_newlines
from layout.proof import InvalidProofInput, Proof


@dataclass(frozen=True, slots=True)
class View:
    title: str
    data: dict
    body: str
    status: int = 200


class InvalidForm(ValueError):
    pass


def string_field(data: dict, key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise InvalidForm(f'缺少有效字段 {key}。')
    return value


def number_field(data: dict, key: str) -> int | str:
    value = data.get(key)
    if type(value) is int or (isinstance(value, str) and value.strip()):
        return value
    raise InvalidForm(f'缺少有效编号 {key}。')


def alert(message: str) -> str:
    return f'<p role="alert">{escape(message)}</p>'


def _form_sections(text: str) -> list[dict[str, str]]:
    sections: list[tuple[str, list[str]]] = []
    for line in normalize_newlines(text).split('\n'):
        if line.startswith('# '):
            sections.append((line[2:], []))
        elif sections:
            if line.startswith(('\\# ', '\\\\')):
                line = line[1:]
            sections[-1][1].append(line)
        elif line != '':
            raise InvalidProofInput('正文前须用以「# 」开头的一行写栏目标题。')
    return [{'title': title, 'text': '\n'.join(lines)} for title, lines in sections]


def _form_text(draft: Draft) -> str:
    lines = []
    for section in draft.manuscript.sections:
        lines.append(f'# {section.title}')
        for line in section.text.split('\n'):
            lines.append('\\' + line if line.startswith(('# ', '\\')) else line)
    return '\n'.join(lines)


def _dimension(value: object, form: bool) -> int:
    if form and isinstance(value, str) and value.isascii() and value.isdecimal():
        try:
            value = int(value)
        except ValueError as exc:
            raise InvalidProofInput('行宽和页高须为正整数。') from exc
    if type(value) is not int or value <= 0:
        raise InvalidProofInput('行宽和页高须为正整数。')
    return value


def draft_form(draft_id: str = '', width: object = 16, height: object = 8, manuscript: str = '') -> str:
    return f'''<form action="/drafts" method="post">
      <label>稿件标识<input name="draft_id" value="{escape(draft_id)}" required></label>
      <label>每行码点数<input name="width" type="number" min="1" value="{escape(str(width))}" required></label>
      <label>每页显示行数<input name="height" type="number" min="1" value="{escape(str(height))}" required></label>
      <label>有序栏目<textarea name="manuscript" rows="10" aria-describedby="section-format">
{escape(manuscript)}</textarea></label>
      <p id="section-format">每个栏目用「# 」开头的一行作标题。正文若以「# 」或反斜杠开头，请在行首加反斜杠。</p>
      <button>保存并生成校样</button>
    </form>'''


def proof_data(proof: Proof) -> dict:
    return {'proof_id': proof.proof_id, 'draft_id': proof.draft_id, 'revision': proof.revision,
            'width': proof.width, 'height': proof.height, 'page_count': len(proof.pages),
            'pages': [{'page_number': page.page_number, 'text': page.text,
                       'lines': [asdict(line) for line in page.lines]} for page in proof.pages]}


def render_page_rows(pages: list[dict]) -> str:
    parts = []
    for page in pages:
        rows = []
        for line in page['lines']:
            label = escape(line['section_title'])
            source = escape(line['section_id'])
            rows.append(f'<tr><td class="source-text">{escape(line["text"])}</td>'
                        f'<td>{label}（{source}）第 {line["source_line"]} 行</td></tr>')
        parts.append(f'<section><h3>第 {page["page_number"]} 页</h3>'
                     '<table><thead><tr><th scope="col">显示行</th><th scope="col">原稿出处</th></tr></thead>'
                     f'<tbody>{"".join(rows)}</tbody></table></section>')
    return ''.join(parts)


def render_proof(proof: Proof) -> str:
    return (f'<p>稿次 {proof.revision} · {proof.width} 码点/行 · {proof.height} 行/页</p>'
            f'<p>校样号 <code>{escape(proof.proof_id)}</code></p>'
            + render_page_rows(proof_data(proof)['pages']))


def show_proof(connection: sqlite3.Connection, draft_id: str, proof: Proof | None = None,
               *, status: int = 200) -> View:
    draft = DraftStore(connection).read_draft(draft_id)
    if proof is None:
        proof = draft.proof()
    # Another editor can save after the POST commits. Keep the saved response and edit link distinct.
    base = f'/drafts/{quote(draft_id, safe="")}'
    body = render_proof(proof) + f'<p><a href="{base}/review">查看当前校样并复核</a></p>'
    if draft.revision == proof.revision:
        body += '<details><summary>编辑当前稿</summary>' + draft_form(
            draft_id, draft.width, draft.height, _form_text(draft)) + '</details>'
    else:
        body += f'<p><a href="{base}/proof">打开更新后的当前稿</a></p>'
    return View(f'校样 · {draft_id}', proof_data(proof), body, status)


def submit_proof(connection: sqlite3.Connection, data: dict, *, form: bool = False) -> View:
    try:
        draft_id = string_field(data, 'draft_id')
        if form:
            text = data.get('manuscript', '')
            sections = _form_sections(text)
        else:
            sections = data.get('sections')
        width = _dimension(data.get('width'), form)
        height = _dimension(data.get('height'), form)
        proof = DraftStore(connection).save_draft(draft_id, sections, width, height)
    except (InvalidProofInput, InvalidForm) as exc:
        editor = draft_form(data.get('draft_id', '') if isinstance(data.get('draft_id'), str) else '',
                            data.get('width', ''), data.get('height', ''),
                            data.get('manuscript', '') if form else '')
        return View('稿件未保存', {'error': 'invalid_proof', 'message': str(exc)}, alert(str(exc)) + editor, 422)
    return show_proof(connection, draft_id, proof)
