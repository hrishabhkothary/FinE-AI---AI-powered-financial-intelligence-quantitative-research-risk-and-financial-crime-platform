"""ULB / OpenML credit-card fraud loader: streaming ARFF parser, checksum-verified download, idempotent ingestion.

Uses a six-row ARFF fixture in the real file layout (no network access). The genuine 151 MB file is only
fetched by `manage.py load-creditcard` or the Data Sources page.
"""
from __future__ import annotations

import hashlib

import pytest
from sqlalchemy import delete, func, select

from app.extensions import db
from app.integrations.base import HttpClient, InvalidResponse, ProviderUnavailable
from app.integrations.datasets import public_datasets as pub


def _row(t: int, amount: str, label: int) -> str:
    features = ",".join(f"{i / 100:.4f}" for i in range(28))
    return f"{t},{features},{amount},'{label}'"


ARFF = "\n".join([
    "% ULB credit-card sample - test fixture",
    "@relation creditcard",
    "@attribute 'Time' numeric",
    *[f"@attribute 'V{i}' numeric" for i in range(1, 29)],
    "@attribute 'Amount' numeric",
    "@attribute 'Class' {0,1}",
    "@data",
    _row(0, "149.62", 0),
    _row(0, "2.69", 0),
    _row(1, "378.66", 1),
    "1,2,3",                      # wrong number of fields -> reported as invalid
    _row(2, "abc", 0),            # non-numeric amount -> reported as invalid
    _row(7, "69.99", 1),
    "",
]) + "\n"
PAYLOAD = ARFF.encode()


class _StreamResponse:
    def __init__(self, status: int, payload: bytes):
        self.status_code, self.payload = status, payload

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def iter_content(self, size):
        for i in range(0, len(self.payload), size):
            yield self.payload[i:i + size]


class _StreamSession:
    """Stand-in for requests.Session.get(..., stream=True)."""

    def __init__(self, payload: bytes, status: int = 200):
        self.payload, self.status, self.calls = payload, status, []

    def get(self, url, **kw):
        self.calls.append(url)
        return _StreamResponse(self.status, self.payload)


def _client(payload: bytes = PAYLOAD, status: int = 200) -> HttpClient:
    return HttpClient(timeout=5, max_retries=0, session=_StreamSession(payload, status), sleep=lambda s: None)


def test_arff_stream_parser_reports_bad_rows_and_respects_limit(tmp_path):
    path = tmp_path / "creditcard.arff"
    path.write_bytes(PAYLOAD)
    rows = list(pub.iter_creditcard_rows(str(path)))
    good = [r for r in rows if "_error" not in r]
    bad = [r for r in rows if "_error" in r]
    assert [r["Class"] for r in good] == [0, 0, 1, 1]
    assert [r["Time"] for r in good] == [0, 0, 1, 7]
    assert good[2]["Amount"] == pytest.approx(378.66) and len(good[0]["features"]) == 28
    assert sorted(b["_error"] for b in bad) == ["expected 31 fields, got 3", "non-numeric field"]
    assert len(list(pub.iter_creditcard_rows(str(path), limit=2))) == 2
    assert pub.ulb_timestamp(3600).isoformat() == "2013-09-01T01:00:00"


def test_download_verifies_checksum_and_leaves_no_partial_file(tmp_path):
    dest = tmp_path / "raw" / "creditcard.arff"
    info = _client().download("https://example.test/creditcard.arff", dest, "openml",
                              expected_md5=hashlib.md5(PAYLOAD).hexdigest(), chunk_size=64)
    assert dest.read_bytes() == PAYLOAD and info["bytes"] == len(PAYLOAD)
    assert info["sha256"] == hashlib.sha256(PAYLOAD).hexdigest()

    bad = tmp_path / "raw" / "tampered.arff"
    with pytest.raises(InvalidResponse, match="Checksum mismatch"):
        _client().download("https://example.test/creditcard.arff", bad, "openml", expected_md5="0" * 32)
    assert not bad.exists() and not list((tmp_path / "raw").glob("*.part"))

    with pytest.raises(ProviderUnavailable):
        _client(b"", status=503).download("https://example.test/creditcard.arff", tmp_path / "raw" / "x.arff", "openml")


def test_load_creditcard_ingests_labelled_rows_idempotently(ctx, monkeypatch):
    from app.models import DataSource, Transaction
    from app.services import data_service

    monkeypatch.setattr(pub, "OPENML_CREDITCARD_MD5", hashlib.md5(PAYLOAD).hexdigest())
    monkeypatch.setitem(ctx.extensions, "fine_http", _client())
    try:
        first = data_service.load_creditcard()
        assert first["status"] == "success", first
        assert (first["rows_read"], first["rows_valid"], first["rows_inserted"], first["rows_invalid"]) == (6, 4, 4, 2)
        rows = db.session.execute(select(Transaction).where(Transaction.dataset_key == "ulb_creditcard")
                                  .order_by(Transaction.external_id)).scalars().all()
        assert [r.external_id for r in rows] == ["ULB-000001", "ULB-000002", "ULB-000003", "ULB-000004"]
        assert [r.label for r in rows] == [0, 0, 1, 1] and all(r.label_kind == "fraud" for r in rows)
        assert not any(r.is_synthetic for r in rows) and len(rows[0].features) == 28

        second = data_service.load_creditcard()  # same file again: nothing new is inserted
        assert second["status"] == "success" and second["rows_inserted"] == 0 and second["rows_duplicate"] == 4
        assert db.session.scalar(select(func.count(Transaction.id))
                                 .where(Transaction.dataset_key == "ulb_creditcard")) == 4
    finally:  # keep the shared session database as other tests expect it
        db.session.rollback()
        db.session.execute(delete(Transaction).where(Transaction.dataset_key == "ulb_creditcard"))
        src = db.session.execute(select(DataSource).where(DataSource.key == "openml_creditcard")).scalar_one()
        src.record_count = 0
        db.session.commit()
