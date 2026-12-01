import hashlib
import json
from dataclasses import dataclass

from layout.linewrap import wrap_source_line
from layout.manuscript import Manuscript
from layout.pagination import ProofPage, paginate


class InvalidProofInput(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class Proof:
    proof_id: str
    draft_id: str
    revision: int
    width: int
    height: int
    pages: tuple[ProofPage, ...]


def proof_identifier(draft_id: str, revision: int, width: int, height: int) -> str:
    signature = json.dumps([draft_id, revision, width, height], separators=(',', ':'))
    return hashlib.sha256(signature.encode('utf-8')).hexdigest()


def make_proof(draft_id: str, revision: int, manuscript: Manuscript, width: int, height: int) -> Proof:
    if type(width) is not int or type(height) is not int or width <= 0 or height <= 0:
        raise InvalidProofInput('行宽和页高须为正整数。')
    display_lines = (
        line
        for section in manuscript.sections
        for source in section.lines
        for line in wrap_source_line(section, source, width)
    )
    pages = paginate(display_lines, height)
    if not pages:
        raise InvalidProofInput('讲义至少需要一条非空源行。')
    return Proof(proof_identifier(draft_id, revision, width, height), draft_id, revision, width, height, pages)
