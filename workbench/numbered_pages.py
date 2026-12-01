import sqlite3
from html import escape

from numbered.copies import (
    NumberedConflict,
    copy_status,
    deliver_numbered,
    open_sequence,
    read_numbered_delivery,
    receive_numbered_sheet,
    reprint_sheet,
    request_seal,
    sequence_status,
    spoil_sheet,
)
from numbered.store import MODE
from press.device import DeviceRig
from workbench.proof_pages import View, alert, render_page_rows, string_field


_MODE_LABEL = {'with_copy': '随册出签', 'after_count': '点齐后出签'}
_BLOCKING_LABEL = {'unconfirmed_batch': '投印批未确认', 'missing_pages': '正文欠页',
                   'seal_missing': '封签未点收', 'out_of_turn': '前序正式件未交出',
                   'delivered': '已交出'}


def _blocking_text(blocking: list[str]) -> str:
    return '、'.join(_BLOCKING_LABEL.get(code, code) for code in blocking) or '无'


def _seal_text(seal: dict | None) -> str:
    if seal is None:
        return '无在用封签'
    state = '已点收' if seal['received'] else '未点收'
    return f'{escape(seal["sheet_id"])}（{state}）'


def _numbered_form(batch_id: int, action: str, button: str) -> str:
    return (f'<form method="post" action="/jobs/{batch_id}/numbered/{action}">'
            f'<label>实纸号<input name="sheet_id" required></label><button>{button}</button></form>')


def show_sequence(connection: sqlite3.Connection, edition_id: int | str, *, status: int = 200) -> View:
    state = sequence_status(connection, edition_id)
    edition = state['edition_id']
    body = (f'<p><a href="/editions/{edition}">返回印样 #{edition}</a></p>'
            f'<p>出签方式：{_MODE_LABEL.get(state["mode"], state["mode"])}。'
            '正式件从 1 连续签发，按号交件，已印封签的号始终归原册。</p>'
            '<form method="post" action="/jobs">'
            f'<input type="hidden" name="edition_id" value="{edition}">'
            '<input type="hidden" name="numbered" value="1">'
            '<button>投印下一编号册</button></form>')
    if state['copies']:
        rows = []
        for copy in state['copies']:
            batch = copy['batch_id']
            if copy['delivered']:
                state_text = (f'已交出 · <a href="/editions/{edition}/numbered/'
                              f'{copy["formal_number"]}">按正式号查阅</a>')
            elif copy['ready']:
                state_text = '可交出'
            else:
                state_text = f'挡办：{_blocking_text(copy["blocking"])}'
            missing = '、'.join(map(str, copy['missing_pages'])) or '无'
            pending = '、'.join(map(escape, copy['pending_replacements'])) or '无'
            rows.append(f'<tr><td>{copy["formal_number"]}</td>'
                        f'<td><a href="/jobs/{batch}/receiving">批 #{batch}</a></td>'
                        f'<td>{_seal_text(copy["seal"])}</td><td>{missing}</td>'
                        f'<td>{pending}</td><td>{state_text}</td></tr>')
        body += ('<table><thead><tr><th scope="col">正式件号</th><th scope="col">批次</th>'
                 '<th scope="col">在用封签</th><th scope="col">欠页</th><th scope="col">待换件</th>'
                 f'<th scope="col">状态</th></tr></thead><tbody>{"".join(rows)}</tbody></table>')
    else:
        body += '<p>序列下还没有编号册。</p>'
    return View(f'编号序列 · 印样 #{edition}', state, body, status)


def open_numbered(connection: sqlite3.Connection, edition_id: int | str) -> View:
    state, created = open_sequence(connection, edition_id)
    view = show_sequence(connection, edition_id, status=201 if created else 200)
    note = '<p>编号序列已开办。</p>' if created else '<p>编号序列此前已开办，仍为同一条序列。</p>'
    return View(view.title, view.data, note + view.body, view.status)


def show_numbered_receiving(connection: sqlite3.Connection, batch_id: int | str) -> View:
    state = copy_status(connection, batch_id)
    batch = state['batch_id']
    edition = state['edition_id']
    expected = '、'.join(map(str, state['expected_pages']))
    missing = '、'.join(map(str, state['missing_pages'])) or '无'
    body = (f'<p><a href="/jobs/{batch}">返回投印批 #{batch}</a> · '
            f'<a href="/editions/{edition}/numbered">编号序列</a></p>'
            f'<p>编号册 · 正式件号 {state["formal_number"]}（{_MODE_LABEL[MODE]}）</p>'
            f'<p>预期页次：{expected}</p><p>欠页：{missing}</p>'
            f'<p>在用封签：{_seal_text(state["seal"])}</p>')
    if state['received']:
        rows = ''.join(
            f'<tr><td>{row["page_number"]}</td><td>{escape(row["sheet_id"])}</td>'
            f'<td>{escape(row["device_task_id"])}</td></tr>' for row in state['received'])
        body += ('<table><thead><tr><th scope="col">实收页次</th><th scope="col">原纸号</th>'
                 f'<th scope="col">设备任务</th></tr></thead><tbody>{rows}</tbody></table>')
    if state['pending_replacements']:
        items = ''.join(f'<li>{escape(sheet)}</li>' for sheet in state['pending_replacements'])
        body += f'<p>待换件（已报废待重出）：</p><ul>{items}</ul>'
    if state['delivery'] is not None:
        number = state['formal_number']
        body += (f'<p>已交出。<a href="/editions/{edition}/numbered/{number}">'
                 f'按正式号 {number} 查阅交件记录</a></p>')
    elif state['job_status'] != 'confirmed':
        body += '<p>该批没有已确认的原纸清单，暂不能点收或交件。</p>'
    else:
        if state['ready']:
            body += ('<p>正文与封签已点齐，且轮到本册，可以交件。</p>'
                     f'<form method="post" action="/jobs/{batch}/deliver"><button>办理交件</button></form>')
        else:
            body += f'<p>挡办原因：{_blocking_text(state["blocking"])}。</p>'
        body += (f'<form method="post" action="/jobs/{batch}/sheets">'
                 '<label>实读原纸号<input name="sheet_id" required></label><button>点收原纸</button></form>'
                 '<details><summary>报废与重出</summary>'
                 + _numbered_form(batch, 'spoil', '报废该纸')
                 + _numbered_form(batch, 'reprint', '按原号重出')
                 + '</details>')
    return View(f'实纸点收 · 批 #{batch}', state, body)


def _conflict_view(connection: sqlite3.Connection, batch_id: int | str, exc: NumberedConflict,
                   extra: dict | None = None) -> View:
    current = show_numbered_receiving(connection, batch_id)
    data = {'error': exc.code, 'message': str(exc), **exc.details, **(extra or {}),
            'receiving': current.data}
    return View(current.title, data, alert(str(exc)) + current.body, 409)


def submit_numbered_sheet(connection: sqlite3.Connection, batch_id: int | str, data: dict) -> View:
    sheet_id = string_field(data, 'sheet_id')
    try:
        result = receive_numbered_sheet(connection, batch_id, sheet_id)
    except NumberedConflict as exc:
        return _conflict_view(connection, batch_id, exc)
    current = show_numbered_receiving(connection, batch_id)
    if result['kind'] == 'seal':
        notice = f'<p>封签 {escape(sheet_id)} 已点收。</p>'
    else:
        notice = f'<p>原纸 {escape(sheet_id)} 对应第 {result["page_number"]} 页。</p>'
    missing = '、'.join(map(str, result['missing_pages'])) or '无'
    notice += f'<p>首次点收回执所列欠页：{missing}。</p>'
    return View(current.title, result, notice + current.body)


def submit_spoil(connection: sqlite3.Connection, batch_id: int | str, data: dict) -> View:
    sheet_id = string_field(data, 'sheet_id')
    try:
        result = spoil_sheet(connection, batch_id, sheet_id)
    except NumberedConflict as exc:
        return _conflict_view(connection, batch_id, exc)
    current = show_numbered_receiving(connection, batch_id)
    notice = f'<p>原纸 {escape(sheet_id)} 已报废，重出后须重新点收。</p>'
    return View(current.title, result, notice + current.body)


def submit_reprint(connection: sqlite3.Connection, device: DeviceRig, batch_id: int | str,
                   data: dict) -> View:
    sheet_id = string_field(data, 'sheet_id')
    try:
        result = reprint_sheet(connection, device, batch_id, sheet_id)
    except NumberedConflict as exc:
        return _conflict_view(connection, batch_id, exc)
    current = show_numbered_receiving(connection, batch_id)
    notice = (f'<p>已按原号重出，新纸号 {escape(result["sheet_id"])}，'
              f'替代已报废的 {escape(sheet_id)}，请重新点收。</p>')
    return View(current.title, result, notice + current.body)


def submit_seal(connection: sqlite3.Connection, batch_id: int | str) -> View:
    try:
        request_seal(connection, batch_id)
    except NumberedConflict as exc:
        return _conflict_view(connection, batch_id, exc)
    raise AssertionError('随册出签的序列不会走到首次出签。')


def _numbered_record_view(record: dict, status: int = 200) -> View:
    number = record['formal_number']
    edition = record['edition_id']
    body = (f'<p>正式件号 {number} · 印样 <a href="/editions/{edition}">#{edition}</a> · '
            f'原批 <a href="/jobs/{record["batch_id"]}">#{record["batch_id"]}</a> · '
            f'<a href="/editions/{edition}/numbered/{number}">按正式号查阅</a></p>'
            f'<p>实交封签 {escape(record["seal_sheet_id"])}</p>')
    for page in record['pages']:
        body += (f'<section><h2>第 {page["page_number"]} 页 · 原纸 {escape(page["sheet_id"])}</h2>'
                 f'<p>设备任务 {escape(page["device_task_id"])}</p>{render_page_rows([page])}</section>')
    return View(f'正式件 #{number}', record, body, status)


def submit_numbered_delivery(connection: sqlite3.Connection, batch_id: int | str) -> View:
    try:
        record = deliver_numbered(connection, batch_id)
    except NumberedConflict as exc:
        return _conflict_view(connection, batch_id, exc)
    return _numbered_record_view(record)


def show_numbered_delivery(connection: sqlite3.Connection, edition_id: int | str,
                           formal_number: int | str) -> View:
    return _numbered_record_view(read_numbered_delivery(connection, edition_id, formal_number))
