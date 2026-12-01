import sqlite3
from html import escape

from numbered.store import NumberedStore
from receiving.delivery import DeliveryIncomplete, deliver_job, delivery_status
from receiving.history import delivery_read
from receiving.sheets import BatchSheetConflict, receive_sheet
from receiving.store import DeliverySnapshot
from workbench.numbered_pages import show_numbered_receiving, submit_numbered_delivery, submit_numbered_sheet
from workbench.proof_pages import View, alert, render_page_rows, string_field


def _numbered(connection: sqlite3.Connection, batch_id: int | str) -> bool:
    return NumberedStore(connection).find_copy(batch_id) is not None


def show_receiving(connection: sqlite3.Connection, batch_id: int | str) -> View:
    if _numbered(connection, batch_id):
        return show_numbered_receiving(connection, batch_id)
    state = delivery_status(connection, batch_id)
    batch = state['batch_id']
    expected = '、'.join(map(str, state['expected_pages']))
    missing = '、'.join(map(str, state['missing_pages'])) or '无'
    body = (f'<p><a href="/jobs/{batch}">返回投印批 #{batch}</a></p>'
            f'<p>预期页次：{expected}</p><p>欠页：{missing}</p>')
    if state['received']:
        rows = ''.join(
            f'<tr><td>{row["page_number"]}</td><td>{escape(row["sheet_id"])}</td>'
            f'<td>{escape(row["device_task_id"])}</td></tr>' for row in state['received']
        )
        body += ('<table><thead><tr><th scope="col">实收页次</th><th scope="col">原纸号</th>'
                 f'<th scope="col">设备任务</th></tr></thead><tbody>{rows}</tbody></table>')
    if state['delivery_id'] is not None:
        delivery_id = state['delivery_id']
        body += f'<p>已交件。<a href="/deliveries/{delivery_id}">查阅交件 #{delivery_id}</a></p>'
    elif state['job_status'] != 'confirmed':
        body += '<p>该批没有已确认的原纸清单，暂不能点收或交件。</p>'
    else:
        if state['ready']:
            body += ('<p>所有页面已点齐，可以交件。</p>'
                     f'<form method="post" action="/jobs/{batch}/deliver"><button>办理交件</button></form>')
        else:
            body += '<p>请从出纸盘找到欠页并输入实读原纸号。</p>'
        body += (f'<form method="post" action="/jobs/{batch}/sheets">'
                 '<label>实读原纸号<input name="sheet_id" required></label><button>点收原纸</button></form>')
    return View(f'实纸点收 · 批 #{batch}', state, body)


def submit_sheet(connection: sqlite3.Connection, batch_id: int | str, data: dict) -> View:
    if _numbered(connection, batch_id):
        return submit_numbered_sheet(connection, batch_id, data)
    sheet_id = string_field(data, 'sheet_id')
    try:
        result = receive_sheet(connection, batch_id, sheet_id)
    except BatchSheetConflict as exc:
        current = show_receiving(connection, batch_id)
        return View(current.title, {'error': exc.code, 'message': str(exc), 'receiving': current.data},
                    alert(str(exc)) + current.body, 409)
    current = show_receiving(connection, batch_id)
    missing = '、'.join(map(str, result['missing_pages'])) or '无'
    notice = (f'<p>原纸 {escape(sheet_id)} 对应第 {result["page_number"]} 页。'
              f'首次点收回执所列欠页：{missing}。</p>')
    return View(current.title, result, notice + current.body)


def _delivery_view(snapshot: DeliverySnapshot) -> View:
    body = (f'<p>原批 <a href="/jobs/{snapshot.batch_id}">#{snapshot.batch_id}</a> · '
            f'印样 <a href="/editions/{snapshot.edition_id}">#{snapshot.edition_id}</a> · '
            f'<a href="/deliveries/{snapshot.delivery_id}">交件原号查阅</a></p>')
    for page in snapshot.pages:
        body += (f'<section><h2>原纸 {escape(page["sheet_id"])}</h2>'
                 f'<p>设备任务 {escape(page["device_task_id"])}</p>{render_page_rows([page])}</section>')
    return View(f'交件 #{snapshot.delivery_id}', snapshot.to_data(), body)


def submit_delivery(connection: sqlite3.Connection, batch_id: int | str) -> View:
    if _numbered(connection, batch_id):
        return submit_numbered_delivery(connection, batch_id)
    try:
        snapshot = deliver_job(connection, batch_id)
    except DeliveryIncomplete as exc:
        current = show_receiving(connection, batch_id)
        data = {'error': 'delivery_incomplete', 'message': str(exc),
                'missing_pages': list(exc.missing_pages)}
        missing = '、'.join(map(str, exc.missing_pages))
        return View(current.title, data, alert(f'{exc} 提交时欠页：{missing}。') + current.body, 409)
    return _delivery_view(snapshot)


def show_delivery(connection: sqlite3.Connection, delivery_id: int | str) -> View:
    return _delivery_view(delivery_read(connection, delivery_id))
