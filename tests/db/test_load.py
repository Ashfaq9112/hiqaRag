from datetime import date

import numpy as np

from chunking.models import Chunk
from db.load import chunk_row, latest_centres, regulation_ref
from ingestion.models import Cover


def make_chunk(**overrides) -> Chunk:
    base = dict(
        chunk_id="MON-1:finding:care-14:0", report_id="MON-1", chunk_type="finding",
        display_text="text", embed_text="header\ntext", token_count=5,
        centre_id="OSV-1", centre_name="Centre", inspection_date=date(2024, 1, 1),
        service_type="nursing_home", chunker_version="v2", content_hash="h",
    )
    return Chunk(**{**base, **overrides})


def make_cover(fieldwork_id: str, day: date, name: str, centre_id: str = "OSV-1") -> Cover:
    return Cover(
        centre_name=name, provider="P", address="Cork", inspection_type="announced",
        inspection_date=day, centre_id=centre_id, fieldwork_id=fieldwork_id, service_type="nursing_home",
    )


def test_ref_is_taken_from_compliance_item_id():
    chunk = make_chunk(chunk_id="MON-1:compliance_item:care-15(1):0", chunk_type="compliance_item")
    assert regulation_ref(chunk) == "15(1)"


def test_ref_keeps_odd_refs_and_registration_series():
    odd = make_chunk(chunk_id="MON-1:compliance_item:care-23(b):0", chunk_type="compliance_item")
    reg = make_chunk(chunk_id="MON-1:compliance_item:registration-8(1):0", chunk_type="compliance_item")
    assert regulation_ref(odd) == "23(b)"
    assert regulation_ref(reg) == "8(1)"


def test_findings_have_no_ref():
    assert regulation_ref(make_chunk()) is None


def test_latest_inspection_wins_for_a_centre():
    covers = [
        make_cover("MON-2", date(2024, 5, 1), "New Name"),
        make_cover("MON-1", date(2023, 5, 1), "Old Name"),
    ]
    (row,) = latest_centres(covers, {"MON-2": "Cork", "MON-1": "Kerry"})
    assert row["centre_name"] == "New Name"
    assert row["county"] == "Cork"


def test_same_day_tie_is_decided_by_fieldwork_id():
    covers = [make_cover("MON-9", date(2024, 1, 1), "B"), make_cover("MON-3", date(2024, 1, 1), "A")]
    assert latest_centres(covers, {})[0]["centre_name"] == "B"
    assert latest_centres(covers[::-1], {})[0]["centre_name"] == "B"


def test_one_row_per_centre():
    covers = [make_cover("MON-1", date(2024, 1, 1), "A", "OSV-1"), make_cover("MON-2", date(2024, 1, 1), "B", "OSV-2")]
    assert len(latest_centres(covers, {})) == 2


def test_chunk_row_converts_regulation_number_and_drops_token_count():
    chunk = make_chunk(series="care", regulation_number="14", regulation_title="Persons in charge")
    row = chunk_row(chunk, np.zeros(3, dtype=np.float32))
    assert row["regulation_number"] == 14
    assert "token_count" not in row
    assert row["service_type"] == "nursing_home"


def test_chunk_row_without_regulation_keeps_nulls():
    row = chunk_row(make_chunk(), np.zeros(3, dtype=np.float32))
    assert row["regulation_number"] is None
    assert row["regulation_ref"] is None
