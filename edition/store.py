import json
import sqlite3
from dataclasses import dataclass

from edition.pages import FrozenPage


class EditionNotFound(LookupError):
    pass


@dataclass(frozen=True, slots=True)
class FrozenEdition:
    edition_id: int
    draft_id: str
    revision: int
    proof_id: str
    width: int
    height: int
    pages: tuple[FrozenPage, ...]

    def to_data(self) -> dict:
        return {'edition_id': self.edition_id, 'draft_id': self.draft_id, 'revision': self.revision,
                'proof_id': self.proof_id, 'width': self.width, 'height': self.height,
                'page_count': len(self.pages), 'pages': [page.to_data() for page in self.pages]}


def create_edition_schema(connection: sqlite3.Connection) -> None:
    connection.execute('''
        CREATE TABLE IF NOT EXISTS editions (
            id INTEGER PRIMARY KEY,
            draft_id TEXT NOT NULL,
            revision INTEGER NOT NULL,
            proof_id TEXT NOT NULL,
            width TEXT NOT NULL,
            height TEXT NOT NULL,
            page_count INTEGER NOT NULL CHECK (page_count > 0),
            pages TEXT NOT NULL,
            FOREIGN KEY (draft_id, revision) REFERENCES draft_revisions (draft_id, revision)
        )
    ''')


class EditionStore:
    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection

    def insert_edition(self, draft_id: str, revision: int, proof_id: str, width: int,
                       height: int, pages: tuple[FrozenPage, ...]) -> FrozenEdition:
        cursor = self.connection.execute('''
            INSERT INTO editions (draft_id, revision, proof_id, width, height, page_count, pages)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        ''', (draft_id, revision, proof_id, str(width), str(height), len(pages),
              json.dumps([page.to_data() for page in pages])))
        return FrozenEdition(cursor.lastrowid, draft_id, revision, proof_id, width, height, pages)

    def read_edition(self, edition_id: int | str) -> FrozenEdition:
        row = self.connection.execute('SELECT * FROM editions WHERE id = ?', (str(edition_id),)).fetchone()
        if row is None:
            raise EditionNotFound('找不到该印样。')
        pages = tuple(FrozenPage.from_data(page) for page in json.loads(row['pages']))
        if row['page_count'] != len(pages):
            raise ValueError('印样记录的总页数与冻结页不一致。')
        return FrozenEdition(row['id'], row['draft_id'], row['revision'], row['proof_id'],
                             int(row['width']), int(row['height']), pages)
