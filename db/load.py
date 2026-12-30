"""Load parsed reports, chunks and the saved bge-large vectors into Postgres.

Full reload: truncates centres/reports/chunks and refills them in ONE transaction.
Any failed check raises, so the transaction rolls back and the tables stay as they were.
"""

import json
import os
from pathlib import Path

import numpy as np
import psycopg
from dotenv import load_dotenv
from pgvector.psycopg import register_vector

from chunking.models import Chunk, ChunkType
from ingestion.models import Cover, ParsedReport

REPORTS_PATH = Path("data/parsed/reports_narr.jsonl")  # same file run_chunking.py reads
CHUNKS_PATH = Path("data/chunks/chunks.jsonl")
VECTORS_PATH = Path("data/embeddings/bge-large.npy")
IDS_PATH = Path("data/embeddings/bge-large_ids.json")
DIMENSION = 1024

CENTRE_SQL = """
INSERT INTO centres (centre_id, centre_name, provider, county, address, service_type)
VALUES (%(centre_id)s, %(centre_name)s, %(provider)s, %(county)s, %(address)s, %(service_type)s)
"""

# parser_version is left out on purpose: ParsedReport does not carry one, so it stays NULL
REPORT_SQL = """
INSERT INTO reports (fieldwork_id, centre_id, inspection_date, inspection_type, service_type, source_file)
VALUES (%(fieldwork_id)s, %(centre_id)s, %(inspection_date)s, %(inspection_type)s,
        %(service_type)s, %(source_file)s)
"""

# tsv is a generated column, so it is not written here
CHUNK_SQL = """
INSERT INTO chunks (
    chunk_id, report_id, chunk_type, part,
    centre_id, centre_name, county, service_type, provider, inspection_date,
    series, regulation_number, regulation_ref, regulation_title, dimension,
    judgment, risk_rating, due_date,
    display_text, embed_text, embedding, chunker_version, content_hash)
VALUES (
    %(chunk_id)s, %(report_id)s, %(chunk_type)s, %(part)s,
    %(centre_id)s, %(centre_name)s, %(county)s, %(service_type)s, %(provider)s, %(inspection_date)s,
    %(series)s, %(regulation_number)s, %(regulation_ref)s, %(regulation_title)s, %(dimension)s,
    %(judgment)s, %(risk_rating)s, %(due_date)s,
    %(display_text)s, %(embed_text)s, %(embedding)s, %(chunker_version)s, %(content_hash)s)
"""


def regulation_ref(chunk: Chunk) -> str | None:
    """Full reference like '15(1)' or '23(b)', only for compliance items.

    The chunk has no field for it; it lives in the chunk_id, e.g.
    'MON-0041321:compliance_item:care-15(1):0'. Findings ('care-14') keep NULL.
    """
    if chunk.chunk_type != ChunkType.COMPLIANCE_ITEM:
        return None
    key = chunk.chunk_id.split(":")[2]  # 'care-15(1)'
    return key.split("-", 1)[1]  # drop the 'care-' / 'registration-' prefix


def latest_centres(covers: list[Cover], county_by_report: dict[str, str | None]) -> list[dict]:
    """One row per centre_id, taking name/provider/address from its most recent inspection.

    The same centre_id is sometimes renamed or changes provider between reports, but the
    centres table holds one row per id. (date, fieldwork_id) makes same-day ties deterministic.
    """
    latest: dict[str, Cover] = {}
    for cover in sorted(covers, key=lambda c: (c.inspection_date, c.fieldwork_id)):
        latest[cover.centre_id] = cover  # later reports overwrite earlier ones
    return [
        {
            "centre_id": c.centre_id,
            "centre_name": c.centre_name,
            "provider": c.provider,
            "county": county_by_report.get(c.fieldwork_id),
            "address": c.address,
            "service_type": c.service_type.value,
        }
        for c in latest.values()
    ]


def chunk_row(chunk: Chunk, vector: np.ndarray) -> dict:
    """Map one Chunk (plus its vector) to the named parameters of CHUNK_SQL."""
    row = chunk.model_dump(mode="json")  # enums become plain strings, dates become ISO strings
    row.pop("token_count")  # not a column
    row["regulation_number"] = int(chunk.regulation_number) if chunk.regulation_number else None
    row["regulation_ref"] = regulation_ref(chunk)
    row["embedding"] = vector
    return row


def connection_string() -> str:
    load_dotenv("docker.env")
    return (
        f"host={os.getenv('POSTGRES_HOST', '127.0.0.1')} port={os.getenv('POSTGRES_PORT', '5432')} "
        f"user={os.getenv('POSTGRES_USER', 'postgres')} password={os.environ['POSTGRES_PASSWORD']} "
        f"dbname={os.environ['POSTGRES_DB']}"
    )


def read_inputs() -> tuple[list[ParsedReport], list[Chunk], np.ndarray, dict[str, int]]:
    with open(REPORTS_PATH, encoding="utf-8") as f:
        reports = [ParsedReport.model_validate_json(line) for line in f]
    with open(CHUNKS_PATH, encoding="utf-8") as f:
        chunks = [Chunk.model_validate_json(line) for line in f]
    vectors = np.load(VECTORS_PATH)
    with open(IDS_PATH, encoding="utf-8") as f:
        ids = json.load(f)

    assert vectors.shape == (len(ids), DIMENSION), f"vector shape {vectors.shape}"
    row_of = {chunk_id: i for i, chunk_id in enumerate(ids)}  # chunk_id -> row in the npy file
    assert len(row_of) == len(ids), "duplicate ids in the embeddings id file"
    missing = [c.chunk_id for c in chunks if c.chunk_id not in row_of]
    assert not missing, f"{len(missing)} chunks have no saved vector, e.g. {missing[:3]}"
    assert len({c.chunk_id for c in chunks}) == len(chunks), "duplicate chunk_ids in chunks file"

    # both directions: no orphan chunks, no report without chunks
    parsed_ids = {r.cover.fieldwork_id for r in reports}
    chunk_report_ids = {c.report_id for c in chunks}
    assert chunk_report_ids <= parsed_ids, f"chunks for unknown reports: {chunk_report_ids - parsed_ids}"
    assert parsed_ids <= chunk_report_ids, f"reports without chunks: {parsed_ids - chunk_report_ids}"
    return reports, chunks, vectors, row_of


def verify(cur: psycopg.Cursor, chunks: list[Chunk], vectors: np.ndarray, row_of: dict[str, int]) -> None:
    """Checks run inside the load transaction; any failure raises and rolls everything back."""
    counts = {t: cur.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in ("centres", "reports", "chunks")}
    print("row counts:", counts)
    assert counts["chunks"] == len(chunks)

    db_types = dict(cur.execute("SELECT chunk_type, count(*) FROM chunks GROUP BY chunk_type").fetchall())
    file_types: dict[str, int] = {}
    for c in chunks:
        file_types[c.chunk_type.value] = file_types.get(c.chunk_type.value, 0) + 1
    assert db_types == file_types, f"chunk_type counts differ: {db_types} vs {file_types}"
    print("chunk types:", db_types)

    assert cur.execute("SELECT count(*) FROM chunks WHERE embedding IS NULL").fetchone()[0] == 0
    assert cur.execute("SELECT count(*) FROM chunks WHERE tsv = ''::tsvector").fetchone()[0] == 0

    # vector round-trip: what Postgres stored equals what is in the npy file
    for chunk in chunks[:: len(chunks) // 3][:3]:
        stored = cur.execute("SELECT embedding FROM chunks WHERE chunk_id = %s", (chunk.chunk_id,)).fetchone()[0]
        assert np.allclose(stored.to_numpy(), vectors[row_of[chunk.chunk_id]], atol=1e-6), chunk.chunk_id

    # self-retrieval: a chunk's own vector must find itself first
    probe = chunks[len(chunks) // 2]
    nearest = cur.execute(
        "SELECT chunk_id FROM chunks ORDER BY embedding <=> %s LIMIT 1", (vectors[row_of[probe.chunk_id]],)
    ).fetchone()[0]
    assert nearest == probe.chunk_id, f"self-retrieval returned {nearest}"

    no_due = [c.chunk_id for c in chunks if c.chunk_type == ChunkType.COMPLIANCE_ITEM and c.due_date is None]
    print(f"compliance items without due_date: {len(no_due)}")

    # a centre whose name changed between reports: the centres row is the latest, chunks keep their own
    renamed = cur.execute("SELECT centre_name FROM centres WHERE centre_id = 'OSV-0000184'").fetchone()
    old_names = cur.execute(
        "SELECT DISTINCT centre_name FROM chunks WHERE centre_id = 'OSV-0000184'"
    ).fetchall()
    print("OSV-0000184 centres row:", renamed, "| names in chunks:", old_names)


def main() -> None:
    reports, chunks, vectors, row_of = read_inputs()
    county_by_report = {c.report_id: c.county for c in chunks}
    centres = latest_centres([r.cover for r in reports], county_by_report)
    report_rows = [
        {**r.cover.model_dump(mode="json", include={"fieldwork_id", "centre_id", "inspection_date",
                                                    "inspection_type", "service_type"}),
         "source_file": r.source_file}
        for r in reports
    ]
    chunk_rows = [chunk_row(c, vectors[row_of[c.chunk_id]]) for c in chunks]

    # `with connect` commits when the block ends cleanly and rolls back if anything raises
    with psycopg.connect(connection_string()) as conn:
        register_vector(conn)  # lets psycopg send numpy arrays to vector columns
        with conn.cursor() as cur:
            cur.execute("TRUNCATE chunks, reports, centres")  # one statement: foreign keys forbid separate ones
            cur.executemany(CENTRE_SQL, centres)
            cur.executemany(REPORT_SQL, report_rows)
            cur.executemany(CHUNK_SQL, chunk_rows)
            verify(cur, chunks, vectors, row_of)
    print("loaded and committed")


if __name__ == "__main__":
    main()
