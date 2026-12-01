import json
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from threading import Thread
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener

from press.device import DeviceRig
from workbench.app import create_app
from workbench.database import open_database


class Loopback:
    def __init__(self, database: Path, device: DeviceRig):
        self.server = create_app(database, device)
        self.base = f'http://127.0.0.1:{self.server.server_port}'
        self.opener = build_opener(ProxyHandler({}))
        self.thread = Thread(target=self.server.serve_forever, kwargs={'poll_interval': 0.02}, daemon=True)
        self.thread.start()
        self.closed = False

    def close(self) -> None:
        if not self.closed:
            self.server.shutdown()
            self.server.server_close()
            self.thread.join()
            self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        self.close()

    def _request(self, path: str, body: bytes | None = None, media: str | None = None) -> tuple[int, str]:
        headers = {'Content-Type': media} if media else {}
        request = Request(self.base + path, data=body, headers=headers)
        try:
            response = self.opener.open(request, timeout=5)
        except HTTPError as exc:
            response = exc
        with response:
            return response.code, response.read().decode('utf-8')

    def page(self, path: str) -> tuple[int, str]:
        return self._request(path)

    def get(self, path: str) -> tuple[int, dict]:
        status, body = self._request('/api' + path)
        return status, json.loads(body)

    def post(self, path: str, body: dict) -> tuple[int, dict]:
        status, content = self._request('/api' + path, json.dumps(body).encode(), 'application/json')
        return status, json.loads(content)

    def form(self, path: str, values: dict) -> tuple[int, str]:
        return self._request(path, urlencode(values).encode(), 'application/x-www-form-urlencoded')


class WorkbenchCase(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix='printroom-test-')
        self.addCleanup(temporary.cleanup)
        self.database = Path(temporary.name) / 'workbench.sqlite3'
        self.device = DeviceRig(serial_prefix='FIXTURE')
        self.http = Loopback(self.database, self.device)
        self.addCleanup(lambda: self.http.close())

    def restart(self) -> None:
        self.http.close()
        self.http = Loopback(self.database, DeviceRig(serial_prefix='AFTER-RESTART'))

    def scalar(self, sql: str, parameters: tuple = ()):
        with closing(open_database(self.database)) as connection:
            return connection.execute(sql, parameters).fetchone()[0]

    def proof(self, *, draft_id: str = 'guide', text: str = '导览\n提示', width: int = 12,
              height: int = 1) -> dict:
        status, proof = self.http.post('/drafts', {'draft_id': draft_id, 'width': width, 'height': height,
                                                 'sections': [{'title': '展品说明', 'text': text}]})
        self.assertEqual(status, 200, proof)
        return proof

    def approve_proof(self, proof: dict) -> dict:
        status, edition = self.http.post(f'/drafts/{proof["draft_id"]}/approve', {'proof_id': proof['proof_id']})
        self.assertEqual(status, 201, edition)
        return edition

    def print_edition(self, edition: dict) -> dict:
        status, job = self.http.post('/jobs', {'edition_id': edition['edition_id']})
        self.assertEqual(status, 201, job)
        return job

    def make_job(self, text: str = '导览\n提示') -> dict:
        return self.print_edition(self.approve_proof(self.proof(text=text)))
