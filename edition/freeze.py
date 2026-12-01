from edition.pages import freeze_pages
from edition.store import EditionStore, FrozenEdition
from layout.proof import Proof


def freeze_edition(store: EditionStore, proof: Proof) -> FrozenEdition:
    return store.insert_edition(proof.draft_id, proof.revision, proof.proof_id,
                                proof.width, proof.height, freeze_pages(proof.pages))
