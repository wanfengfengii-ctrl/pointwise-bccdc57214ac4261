import json
import re
import sqlite3
from dataclasses import dataclass

from layout.manuscript import Manuscript, build_manuscript
from layout.proof import InvalidProofInput, Proof, make_proof


class DraftNotFound(LookupError):
    pass


@dataclass(frozen=True, slots=True)
class Draft:
    draft_id: str
    revision: int
    width: int
    height: int
    manuscript: Manuscript

    def proof(self) -> Proof:
        return make_proof(self.draft_id, self.revision, self.manuscript, self.width, self.height)


def create_draft_schema(connection: sqlite3.Connection) -> None:
    connection.execute('''
        CREATE TABLE IF NOT EXISTS draft_revisions (
            draft_id TEXT NOT NULL,
            revision INTEGER NOT NULL CHECK (revision > 0),
            width TEXT NOT NULL,
            height TEXT NOT NULL,
            sections TEXT NOT NULL,
            PRIMARY KEY (draft_id, revision)
        )
    ''')


class DraftStore:
    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection

    def _current(self, draft_id: str) -> Draft | None:
        row = self.connection.execute('''
            SELECT revision, width, height, sections
            FROM draft_revisions WHERE draft_id = ? ORDER BY revision DESC LIMIT 1
        ''', (draft_id,)).fetchone()
        if row is None:
            return None
        manuscript = build_manuscript(json.loads(row['sections']))
        return Draft(draft_id, row['revision'], int(row['width']), int(row['height']), manuscript)

    def read_draft(self, draft_id: str) -> Draft:
        current = self._current(draft_id)
        if current is None:
            raise DraftNotFound('找不到该稿件。')
        return current

    def save_draft(self, draft_id: str, sections: object, width: int, height: int) -> Proof:
        if not isinstance(draft_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', draft_id):
            raise InvalidProofInput('稿件标识须为 1 至 64 个字母、数字、下划线或连字符。')
        try:
            manuscript = build_manuscript(sections)
        except ValueError as exc:
            raise InvalidProofInput(str(exc)) from exc
        with self.connection:
            self.connection.execute('BEGIN IMMEDIATE')
            current = self._current(draft_id)
            if current and (manuscript, width, height) == (current.manuscript, current.width, current.height):
                # Validate even on reuse because True and 1 compare equal in Python.
                return make_proof(draft_id, current.revision, manuscript, width, height)
            revision = 1 if current is None else current.revision + 1
            proof = make_proof(draft_id, revision, manuscript, width, height)
            self.connection.execute('''
                INSERT INTO draft_revisions (draft_id, revision, width, height, sections)
                VALUES (?, ?, ?, ?, ?)
            ''', (draft_id, revision, str(width), str(height), json.dumps(manuscript.to_data())))
            return proof
