import sqlite3

from edition.freeze import freeze_edition
from edition.store import EditionStore, FrozenEdition
from layout.drafts import DraftStore
from layout.proof import Proof


class StaleProof(Exception):
    def __init__(self, seen_proof_id: str, current_proof_id: str):
        super().__init__('所见校样已过期，请重新查看当前校样。')
        self.seen_proof_id = seen_proof_id
        self.current_proof_id = current_proof_id


def review_proof(connection: sqlite3.Connection, draft_id: str) -> Proof:
    return DraftStore(connection).read_draft(draft_id).proof()


def approve(connection: sqlite3.Connection, draft_id: str, seen_proof_id: str) -> FrozenEdition:
    with connection:
        connection.execute('BEGIN IMMEDIATE')
        current = review_proof(connection, draft_id)
        if current.proof_id != seen_proof_id:
            raise StaleProof(seen_proof_id, current.proof_id)
        return freeze_edition(EditionStore(connection), current)
