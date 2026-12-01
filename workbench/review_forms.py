import sqlite3
from html import escape
from urllib.parse import quote

from edition.review import StaleProof, approve, review_proof
from edition.store import EditionStore, FrozenEdition
from workbench.proof_pages import View, alert, proof_data, render_page_rows, render_proof, string_field


def show_review(connection: sqlite3.Connection, draft_id: str) -> View:
    proof = review_proof(connection, draft_id)
    base = f'/drafts/{quote(draft_id, safe="")}'
    form = (f'<form method="post" action="{base}/approve">'
            f'<input type="hidden" name="proof_id" value="{escape(proof.proof_id)}">'
            '<button>批准并冻结所见校样</button></form>'
            f'<p><a href="{base}/proof">返回当前稿</a></p>')
    return View(f'复核 · {draft_id}', proof_data(proof), render_proof(proof) + form)


def _edition_view(edition: FrozenEdition, status: int = 200) -> View:
    value = edition.to_data()
    body = (f'<p>稿次 {edition.revision} · 共 {len(edition.pages)} 页</p>'
            f'<p>所审校样 <code>{escape(edition.proof_id)}</code></p>'
            f'<p><a href="/editions/{edition.edition_id}">印样原号查阅</a></p>'
            + render_page_rows(value['pages'])
            + '<form method="post" action="/jobs">'
            f'<input type="hidden" name="edition_id" value="{edition.edition_id}">'
            '<button>全页投印</button></form>')
    return View(f'冻结印样 #{edition.edition_id}', value, body, status)


def submit_approval(connection: sqlite3.Connection, draft_id: str, data: dict) -> View:
    seen = string_field(data, 'proof_id')
    try:
        edition = approve(connection, draft_id, seen)
    except StaleProof as exc:
        body = (alert(str(exc)) + f'<p>所见号 <code>{escape(exc.seen_proof_id)}</code></p>'
                f'<p>当前号 <code>{escape(exc.current_proof_id)}</code></p>'
                f'<p><a href="/drafts/{quote(draft_id, safe="")}/review">重新查看当前校样</a></p>')
        value = {'error': 'stale_proof', 'message': str(exc), 'seen_proof_id': exc.seen_proof_id,
                 'current_proof_id': exc.current_proof_id}
        return View('校样需要重新复核', value, body, 409)
    return _edition_view(edition, 201)


def show_edition(connection: sqlite3.Connection, edition_id: int | str) -> View:
    return _edition_view(EditionStore(connection).read_edition(edition_id))
