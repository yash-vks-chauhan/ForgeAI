import hashlib
import json
from datetime import date

import pytest

from forgeai.documents import SOURCE_POLICY_FILENAME, load_corpus
from forgeai.source_policy import parse_source_policy

_HEADER = "part_number,description,unit,currency,unit_price\n"


def _entry(path="current.csv", **overrides):
    return {
        "path": path,
        "supplier": "Quay Supply",
        "revision": "rev-b",
        "status": "approved",
        "effective_from": "2026-11-01",
        **overrides,
    }


def _policy(*entries, **overrides):
    return {
        "schema_version": 1,
        "as_of": "2026-11-27",
        "purchasing_policy": "policy.md",
        "catalogues": list(entries) or [_entry()],
        **overrides,
    }


def _write_policy(root, contents=None):
    payload = json.dumps(contents or _policy(), indent=2).encode()
    (root / SOURCE_POLICY_FILENAME).write_bytes(payload)
    return payload


def _write_docs(root):
    (root / "policy.md").write_text("Purchasing policy requires a recorded approval.")
    (root / "current.csv").write_text(_HEADER + "SP-042,Gasket,each,USD,135\n")


def test_authority_and_all_catalogues_stay_in_snapshot_but_out_of_generic_retrieval(tmp_path):
    _write_docs(tmp_path)
    (tmp_path / "past.csv").write_text(_HEADER + "SP-042,Gasket,each,USD,120\n")
    payload = _write_policy(
        tmp_path,
        _policy(
            _entry(effective_to="2026-11-27", vessels=[" Harbor  Trader "]),
            _entry("past.csv", revision="rev-a", status="superseded"),
        ),
    )

    corpus = load_corpus(tmp_path)
    by_path = {doc.path: doc for doc in corpus.documents}
    assert set(by_path) == {SOURCE_POLICY_FILENAME, "current.csv", "past.csv", "policy.md"}
    assert by_path[SOURCE_POLICY_FILENAME].kind == "source_policy"
    assert by_path[SOURCE_POLICY_FILENAME].sha256 == hashlib.sha256(payload).hexdigest()
    assert {chunk.document_id for chunk in corpus.chunks} == {by_path["policy.md"].id}
    assert corpus.csv_rows == {}
    assert corpus.search("SP-042 Gasket") == []
    assert set(corpus.governed_rows) == {by_path["current.csv"].id, by_path["past.csv"].id}
    assert {chunk.locator for chunk in corpus.governed_chunks} == {"row 2"}
    assert len(corpus.governed_chunks) == 2
    assert corpus.source_policy.as_of == date(2026, 11, 27)
    active, past = corpus.source_policy.catalogues
    assert active.vessels == ("Harbor Trader",)
    assert active.applies_on(date(2026, 11, 1))
    assert active.applies_on(corpus.source_policy.as_of)
    assert not active.applies_on(date(2026, 11, 28))
    assert not past.applies_on(corpus.source_policy.as_of)


def test_without_opt_in_csvs_still_load_normally(tmp_path):
    _write_docs(tmp_path)
    corpus = load_corpus(tmp_path)
    assert corpus.source_policy is None
    assert corpus.governed_rows == {}
    assert corpus.governed_chunks == []
    row = next(iter(corpus.csv_rows.values()))[0]
    assert row.values["part_number"] == "SP-042"
    assert corpus.search("gasket")[0].id == row.chunk_id


@pytest.mark.parametrize(
    ("data", "error"),
    [
        (_policy(schema_version=True), "integer schema_version"),
        (_policy(schema_version=2), "schema_version"),
        (_policy(as_of="2026-11-27T00:00:00Z"), "YYYY-MM-DD"),
        (_policy(as_of="2026-02-30"), "as_of"),
        (_policy(_entry(supplier="  ")), "supplier"),
        (_policy(_entry(status="pending")), "status"),
        (_policy(_entry(effective_to="2026-10-31")), "effective_to"),
        (_policy(_entry(vessels=["Dawn Trader", " dawn  trader "])), "distinct names"),
        (_policy(_entry("../outside.csv")), "relative POSIX path"),
        (_policy(purchasing_policy="/absolute/policy.md"), "relative POSIX path"),
        (_policy(_entry(), _entry("CURRENT.CSV")), "declared exactly once"),
    ],
)
def test_invalid_policy_schema_is_rejected(data, error):
    with pytest.raises(ValueError, match=error):
        parse_source_policy(json.dumps(data).encode())


def test_duplicate_json_keys_are_rejected():
    with pytest.raises(ValueError, match="unique keys"):
        parse_source_policy(b'{"schema_version":1,"nested":{"status":"a","status":"b"}}')


@pytest.mark.parametrize(
    ("filename", "data", "error"),
    [
        ("undeclared.csv", _HEADER + "SP-043,Ring,each,USD,12\n", "Undeclared CSV"),
        ("current.csv", "part_number,unit_price\nSP-042,135\n", "missing columns"),
        ("current.csv", _HEADER, "no nonempty data rows"),
        ("current.csv", _HEADER + "SP-042,Gasket,each,USD,-12\n", "nonnegative decimal"),
        ("current.csv", _HEADER + "SP-042,Gasket,each,$,12\n", "three-letter code"),
        ("current.csv", _HEADER + "SP-042,,each,USD,12\n", "description"),
        ("current.csv", _HEADER + "SP- 042,Gasket,each,USD,12\n", "single identifier"),
        (
            "current.csv",
            _HEADER + "SP-042,Gasket,each,USD,12\n sp-042 ,Gasket,each,USD,15\n",
            "duplicate part_number",
        ),
        ("current.csv", _HEADER + "SP-042,Gasket,each,USD,12\nbroken,row\n", "row 3"),
        ("policy.md", "\n\n", "must be a readable"),
    ],
)
def test_invalid_governed_documents_fail_closed(tmp_path, filename, data, error):
    _write_docs(tmp_path)
    _write_policy(tmp_path)
    (tmp_path / filename).write_text(data)
    with pytest.raises(ValueError, match=error):
        load_corpus(tmp_path)


def test_missing_catalogue_or_purchase_policy_is_rejected(tmp_path):
    _write_docs(tmp_path)
    _write_policy(tmp_path, _policy(_entry(), _entry("missing.csv")))
    with pytest.raises(ValueError, match="Missing CSV catalogues.*missing.csv"):
        load_corpus(tmp_path)
    _write_policy(tmp_path, _policy(purchasing_policy="missing.md"))
    with pytest.raises(ValueError, match="missing.md.*must be a readable"):
        load_corpus(tmp_path)


def test_nested_policy_cannot_silently_fall_back_to_generic_retrieval(tmp_path):
    _write_docs(tmp_path)
    nested = tmp_path / "separate"
    nested.mkdir()
    _write_policy(nested)
    with pytest.raises(ValueError, match="at the document root"):
        load_corpus(tmp_path)


def test_source_policy_symlink_is_rejected(tmp_path):
    _write_docs(tmp_path)
    contents = tmp_path / "policy-copy.json"
    contents.write_text(json.dumps(_policy()))
    (tmp_path / SOURCE_POLICY_FILENAME).symlink_to(contents)
    with pytest.raises(ValueError, match="regular file at the document root"):
        load_corpus(tmp_path)
