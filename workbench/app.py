import argparse
import json
from contextlib import closing
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from edition.store import EditionNotFound
from layout.drafts import DraftNotFound
from numbered.copies import (
    NumberedConflict,
    NumberedCopyNotFound,
    NumberedDeliveryNotFound,
    NumberedSequenceNotFound,
    SequenceNotOpen,
)
from press.device import DeviceRig
from press.dispatch import InvalidPrintPlan
from press.store import JobNotFound
from receiving.history import DeliveryNotFound
from workbench.database import initialize_database, open_database
from workbench.numbered_pages import (
    open_numbered,
    show_numbered_delivery,
    show_sequence,
    submit_reprint,
    submit_seal,
    submit_spoil,
)
from workbench.press_pages import show_job, submit_print
from workbench.proof_pages import InvalidForm, View, alert, draft_form, number_field, show_proof, string_field, submit_proof
from workbench.receiving_pages import show_delivery, show_receiving, submit_delivery, submit_sheet
from workbench.review_forms import show_edition, show_review, submit_approval


_STYLES = '''
:root { font: 16px/1.6 system-ui, sans-serif; color: #202721; background: #f7f6ef; }
body { max-width: 60rem; margin: auto; padding: 1.25rem; }
header { border-bottom: 2px solid #426550; padding-bottom: .6rem; }
h1 { line-height: 1.25; } h2, h3 { margin-bottom: .4rem; }
a { color: #215039; } section { margin-block: 1.25rem; }
form { display: grid; gap: .65rem; max-width: 45rem; margin-block: 1rem; }
label { display: grid; gap: .2rem; }
input, textarea, button { font: inherit; padding: .4rem .55rem; border: 1px solid #6e766e; border-radius: .2rem; }
button { justify-self: start; background: #254c3a; color: white; padding-inline: 1rem; }
code { overflow-wrap: anywhere; } table { width: 100%; border-collapse: collapse; background: white; }
th, td { border-bottom: 1px solid #b7c0b6; padding: .45rem .65rem; text-align: left; }
.source-text { white-space: pre-wrap; overflow-wrap: anywhere; }
[role=alert] { background: #fff0df; color: #632f12; padding: .6rem; }
'''


class RequestError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def _document(title: str, body: str) -> str:
    title = escape(title)
    return (f'<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<title>{title} · 易读讲义印房</title><style>{_STYLES}</style>'
            '<body><header><a href="/">易读讲义印房</a></header>'
            f'<main><h1>{title}</h1>{body}</main></body></html>')


def _lookup(action: str, name: str, label: str) -> str:
    return (f'<form action="/{action}" method="get"><label>{label}<input name="{name}" required></label>'
            '<button>查阅</button></form>')


def _home() -> View:
    body = '<section><h2>录入讲义</h2>' + draft_form() + '</section>'
    body += '<section><h2>按原号查阅</h2>'
    body += _lookup('drafts', 'draft_id', '稿件标识')
    body += _lookup('editions', 'edition_id', '印样号')
    body += _lookup('jobs', 'batch_id', '投印批号')
    body += _lookup('deliveries', 'delivery_id', '交件号') + '</section>'
    return View('易读讲义印房', {'collections': ['drafts', 'editions', 'jobs', 'deliveries']}, body)


def _form_values(text: str) -> dict[str, str]:
    return {key: values[-1] for key, values in parse_qs(text, keep_blank_values=True).items()}


def _error(status: int, code: str, message: str) -> View:
    return View('请求未办理', {'error': code, 'message': message}, alert(message), status)


class WorkbenchServer(ThreadingHTTPServer):
    def __init__(self, address: tuple[str, int], database: Path, device: DeviceRig):
        self.database = database
        self.device = device
        super().__init__(address, WorkbenchHandler)


class WorkbenchHandler(BaseHTTPRequestHandler):
    server: WorkbenchServer

    def do_GET(self) -> None:
        self._handle('GET')

    def do_POST(self) -> None:
        self._handle('POST')

    def _read_data(self) -> tuple[dict, bool]:
        try:
            length = int(self.headers.get('Content-Length', '0'))
        except ValueError as exc:
            raise RequestError(400, '无效的请求长度。') from exc
        if length < 0:
            raise RequestError(400, '无效的请求长度。')
        if length > 2 * 1024 * 1024:
            raise RequestError(413, '请求超过 2 MiB。')
        media = self.headers.get_content_type()
        try:
            text = self.rfile.read(length).decode('utf-8')
            if media == 'application/json':
                value = json.loads(text)
                if not isinstance(value, dict):
                    raise RequestError(400, 'JSON 请求须为对象。')
                return value, False
            if media == 'application/x-www-form-urlencoded':
                return _form_values(text), True
        except ValueError as exc:
            raise RequestError(400, '无法读取请求正文。') from exc
        if length == 0:
            return {}, False
        raise RequestError(415, '请使用 JSON 或网页表单提交。')

    def _handle(self, method: str) -> None:
        wants_json = self.path == '/api' or self.path.startswith(('/api/', '/api?'))
        try:
            location = urlsplit(self.path)
            path = [unquote(part) for part in location.path.strip('/').split('/')] if location.path.strip('/') else []
            if path and path[0] == 'api':
                wants_json = True
                path = path[1:]
            query = _form_values(location.query)
            data, form = self._read_data() if method == 'POST' else ({}, False)
            with closing(open_database(self.server.database)) as connection:
                view = self._route(connection, method, path, query, data, form)
        except (DraftNotFound, EditionNotFound, JobNotFound, DeliveryNotFound,
                NumberedSequenceNotFound, NumberedCopyNotFound, NumberedDeliveryNotFound) as exc:
            view = _error(404, 'not_found', str(exc))
        except InvalidForm as exc:
            view = _error(422, 'invalid_input', str(exc))
        except InvalidPrintPlan as exc:
            view = _error(409, 'invalid_print_plan', str(exc))
        except SequenceNotOpen as exc:
            view = _error(409, 'sequence_not_open', str(exc))
        except NumberedConflict as exc:
            view = _error(409, exc.code, str(exc))
        except RequestError as exc:
            view = _error(exc.status, 'invalid_request', str(exc))
        if wants_json:
            content = json.dumps(view.data, ensure_ascii=False).encode('utf-8')
            media = 'application/json'
        else:
            content = _document(view.title, view.body).encode('utf-8')
            media = 'text/html'
        self.send_response(view.status)
        self.send_header('Content-Type', f'{media}; charset=utf-8')
        self.send_header('Content-Length', str(len(content)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(content)

    def _route(self, connection, method: str, path: list[str], query: dict, data: dict, form: bool) -> View:
        match method, path:
            case 'GET', []:
                return _home()
            case 'POST', ['drafts']:
                return submit_proof(connection, data, form=form)
            case 'GET', ['drafts']:
                return show_proof(connection, string_field(query, 'draft_id'))
            case 'GET', ['drafts', draft_id, 'proof']:
                return show_proof(connection, draft_id)
            case 'GET', ['drafts', draft_id, 'review']:
                return show_review(connection, draft_id)
            case 'POST', ['drafts', draft_id, 'approve']:
                return submit_approval(connection, draft_id, data)
            case 'GET', ['editions']:
                return show_edition(connection, number_field(query, 'edition_id'))
            case 'GET', ['editions', edition_id]:
                return show_edition(connection, edition_id)
            case 'POST', ['editions', edition_id, 'numbered']:
                return open_numbered(connection, edition_id)
            case 'GET', ['editions', edition_id, 'numbered']:
                return show_sequence(connection, edition_id)
            case 'GET', ['editions', edition_id, 'numbered', formal_number]:
                return show_numbered_delivery(connection, edition_id, formal_number)
            case 'POST', ['jobs']:
                return submit_print(connection, self.server.device, data)
            case 'GET', ['jobs']:
                return show_job(connection, number_field(query, 'batch_id'))
            case 'GET', ['jobs', batch_id]:
                return show_job(connection, batch_id)
            case 'GET', ['jobs', batch_id, 'receiving']:
                return show_receiving(connection, batch_id)
            case 'POST', ['jobs', batch_id, 'sheets']:
                return submit_sheet(connection, batch_id, data)
            case 'POST', ['jobs', batch_id, 'deliver']:
                return submit_delivery(connection, batch_id)
            case 'POST', ['jobs', batch_id, 'numbered', 'seal']:
                return submit_seal(connection, batch_id)
            case 'POST', ['jobs', batch_id, 'numbered', 'spoil']:
                return submit_spoil(connection, batch_id, data)
            case 'POST', ['jobs', batch_id, 'numbered', 'reprint']:
                return submit_reprint(connection, self.server.device, batch_id, data)
            case 'GET', ['deliveries']:
                return show_delivery(connection, number_field(query, 'delivery_id'))
            case 'GET', ['deliveries', delivery_id]:
                return show_delivery(connection, delivery_id)
            case _:
                return _error(404, 'not_found', '找不到该办理入口。')


def create_app(database: str | Path, device: DeviceRig | None = None, *,
               host: str = '127.0.0.1', port: int = 0) -> WorkbenchServer:
    path = Path(database)
    initialize_database(path)
    return WorkbenchServer((host, port), path, device if device is not None else DeviceRig())


def main() -> None:
    parser = argparse.ArgumentParser(description='运行易读讲义印房工作台')
    parser.add_argument('--db', type=Path, default=Path('printroom.sqlite3'))
    parser.add_argument('--port', type=int, default=8000)
    options = parser.parse_args()
    with create_app(options.db, port=options.port) as server:
        print(f'http://127.0.0.1:{server.server_port}/', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
