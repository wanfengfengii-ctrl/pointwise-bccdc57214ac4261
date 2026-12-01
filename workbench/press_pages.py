import sqlite3
from html import escape

from press.device import DeviceRig
from press.jobs import job_read, print_job
from press.store import PrintJob
from workbench.proof_pages import View, number_field


_REASON = {'device_rejected': '设备拒绝本次任务。', 'reply_lost': '投印提交未收到回包。',
           'out_of_paper': '供纸不足。', 'invalid_receipt': '回包的原纸清单未通过核对。'}


def _job_view(job: PrintJob, status: int = 200) -> View:
    pages = '、'.join(map(str, job.plan.expected_pages))
    body = (f'<p><a href="/jobs/{job.batch_id}">投印批原号查阅</a> · '
            f'<a href="/editions/{job.plan.edition_id}">印样 #{job.plan.edition_id}</a></p>'
            f'<p>应印页次：{pages}</p>')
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
    return View(f'投印批 #{job.batch_id}', job.to_data(), body, status)


def submit_print(connection: sqlite3.Connection, device: DeviceRig, data: dict) -> View:
    return _job_view(print_job(connection, device, number_field(data, 'edition_id')), 201)


def show_job(connection: sqlite3.Connection, batch_id: int | str) -> View:
    return _job_view(job_read(connection, batch_id))
