import sqlite3
from contextlib import closing
from pathlib import Path

from edition.store import create_edition_schema
from layout.drafts import create_draft_schema
from numbered.store import create_numbered_schema
from press.store import create_job_schema
from receiving.store import create_receiving_schema


def open_database(path: str | Path) -> sqlite3.Connection:
    connection = sqlite3.connect(path, timeout=5, isolation_level=None)
    connection.row_factory = sqlite3.Row
    connection.execute('PRAGMA foreign_keys = ON')
    return connection


def initialize_database(path: str | Path) -> None:
    with closing(open_database(path)) as connection, connection:
        connection.execute('BEGIN IMMEDIATE')
        create_draft_schema(connection)
        create_edition_schema(connection)
        create_job_schema(connection)
        create_receiving_schema(connection)
        create_numbered_schema(connection)
