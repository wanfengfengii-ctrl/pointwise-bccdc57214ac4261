import json
from contextlib import closing
from pathlib import Path

from edition.review import approve
from layout.drafts import DraftStore
from press.device import DeviceRig
from press.jobs import print_job
from receiving.delivery import DeliveryIncomplete, deliver_job, delivery_status
from receiving.sheets import receive_sheet
from workbench.database import (
    create_draft_schema,
    create_edition_schema,
    create_job_schema,
    create_receiving_schema,
    open_database,
)


def run(sample: dict) -> dict:
    rig = DeviceRig(serial_prefix="NUMBERED-BASE")
    with closing(open_database(":memory:")) as db:
        for create_schema in (create_draft_schema, create_edition_schema,
                              create_job_schema, create_receiving_schema):
            create_schema(db)
        draft = sample["draft"]
        draft_id = draft["draft_id"]
        proof = DraftStore(db).save_draft(draft_id, draft["sections"], draft["width"], draft["height"])
        edition = approve(db, draft_id, proof.proof_id)
        batches = {}
        for copy in sample["copies"]:
            rig.load_supply("default", tuple(copy["body_stock"]))
            job = print_job(db, rig, edition.edition_id)
            assert job.status == "confirmed", job
            assert [entry.sheet_id for entry in job.manifest] == copy["body_stock"], job
            batches[copy["label"]] = job.batch_id
            for sheet_id in copy["first_scan"]:
                receive_sheet(db, job.batch_id, sheet_id)

        a_missing = delivery_status(db, batches["A"])["missing_pages"]
        assert a_missing == [2], a_missing
        try:
            deliver_job(db, batches["A"])
        except DeliveryIncomplete as exc:
            assert list(exc.missing_pages) == a_missing, exc.missing_pages
        else:
            raise AssertionError("A 册欠页时不应交件")
        delivered = deliver_job(db, batches["B"])
        assert delivered.delivery_id == 1 and delivered.batch_id == batches["B"], delivered
        b_paper = [page["sheet_id"] for page in delivered.pages]
        assert b_paper == ["B01", "B02"], b_paper
        tray = [[sheet.sheet_id, sheet.text] for sheet in rig.read_tray()]
        assert tray == [["A01", "甲页"], ["A02", "乙页"],
                        ["B01", "甲页"], ["B02", "乙页"]], tray
        return {"a_missing": a_missing, "b_ordinary_delivery_id": delivered.delivery_id,
                "b_batch_id": delivered.batch_id, "b_paper": b_paper, "tray": tray}


def main() -> None:
    sample = json.loads(Path(__file__).with_name("numbered.json").read_text(encoding="utf-8"))
    print(json.dumps(run(sample), ensure_ascii=False))


if __name__ == "__main__":
    main()
