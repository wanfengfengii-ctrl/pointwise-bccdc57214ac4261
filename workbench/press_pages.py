import sqlite3
from html import escape

from numbered.copies import print_numbered
from numbered.store import MODE, NumberedStore
from press.device import DeviceRig
from press.jobs import job_read, print_job
from press.store import PrintJob
from workbench.proof_pages import View, number_field


_REASON = {'device_rejected': '设备拒绝本次任务。', 'reply_lost': '投印提交未收到回包。',
           'out_of_paper': '供纸不足。', 'invalid_receipt': '回包的原纸清单未通过核对。'}


def _job_view(job: PrintJob, status: int = 200, connection: sqlite3.Connection | None = None) -> View:
    pages = '、'.join(map(str, job.plan.expected_pages))
    body = (f'<p><a href="/jobs/{job.batch_id}">投印批原号查阅</a> · '
            f'<a href="/editions/{job.plan.edition_id}">印样 #{job.plan.edition_id}</a></p>'
            f'<p>应印页次：{pages}</p>')
    data = job.to_data()
    if connection is not None:
        copy = NumberedStore(connection).find_copy(job.batch_id)
    else:
        copy = None
    if copy is not None:
        papers = NumberedStore(connection).list_papers(copy.batch_id)
        seal = next((paper for paper in papers if paper.kind == 'seal' and paper.active), None)
        data = {**data, 'numbered': True, 'mode': MODE, 'formal_number': copy.formal_number,
                'seal_sheet_id': seal.sheet_id if seal is not None else None}
        body += (f'<p>编号册 · 正式件号 {copy.formal_number} · '
                 f'<a href="/editions/{copy.edition_id}/numbered">编号序列</a></p>')
    if job.status == 'confirmed':
        rows = ''.join(f'<tr><td>{row.page_number}</td><td>{escape(row.sheet_id)}</td></tr>'
                       for row in job.manifest)
        body += (f'<p>已确认 · 设备任务 {escape(job.device_task_id)}</p>'
                 '<table><thead><tr><th scope="col">页次</th><th scope="col">原纸号</th></tr></thead>'
                 f'<tbody>{rows}</tbody></table>'
                 f'<p><a href="/jobs/{job.batch_id}/receiving">办理实纸点收</a></p>')
    elif job.status == 'unconfirmed':
        reason = _REASON.get(job.reason, '设备结果尚未确认。')
        body += f'<p role="alert">未确认。{escape(reason)} 原请求已保存，当前无法按清单点收。</p>'
    else:
        body += '<p>原请求已登记，等待设备结果。</p>'
    return View(f'投印批 #{job.batch_id}', data, body, status)


def _wants_numbered(data: dict) -> bool:
    return data.get('numbered') in (True, '1', 'true')


def submit_print(connection: sqlite3.Connection, device: DeviceRig, data: dict) -> View:
    edition_id = number_field(data, 'edition_id')
    if _wants_numbered(data):
        return _job_view(print_numbered(connection, device, edition_id), 201, connection)
    return _job_view(print_job(connection, device, edition_id), 201, connection)


def show_job(connection: sqlite3.Connection, batch_id: int | str) -> View:
    return _job_view(job_read(connection, batch_id), connection=connection)
