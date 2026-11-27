"""Comparison regressions using synthetic traces and no model calls."""

import hashlib
import json
import shutil
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

from forgeai import cli, comparisons
from forgeai.contracts import AgentDefinition, ChatResponse, RetrievalSettings
from forgeai.documents import load_corpus
from forgeai.evalset import EvalCase, EvalSuite, ExpectedFact, FactEvidence
from forgeai.factory import source_manifest
from forgeai.judge import CaseResult, summarize_results
from forgeai.pipeline import RunResult, write_json
from forgeai.purchase_quote import prepare_purchase_quote
from forgeai.runtime import AnswerEvidence, AnswerTrace
from forgeai.tools import ToolRegistry


def _case(corpus, case_id, source_path, quote):
    document = next(document for document in corpus.documents if document.path == source_path)
    chunk = next(
        chunk
        for chunk in (*corpus.chunks, *corpus.governed_chunks)
        if chunk.document_id == document.id
    )
    return EvalCase(
        id=case_id,
        question=f"What rule applies in case {case_id}?",
        category="single",
        expected_status="answer",
        expectation="State the source rule.",
        facts=[
            ExpectedFact(
                text=quote,
                evidence=[
                    FactEvidence(
                        chunk_id=chunk.id,
                        quote=quote,
                        source_id=document.id,
                        source_path=document.path,
                        source_sha256=document.sha256,
                        locator=chunk.locator,
                    )
                ],
            )
        ],
    )


def _score(suite, outcomes, replies=None):
    replies = replies or {}
    return summarize_results(
        [
            CaseResult(
                case_id=case.id,
                question=case.question,
                category=case.category,
                expected_status=case.expected_status,
                outcome=outcomes[case.id],
                failure="prompt_defect" if outcomes[case.id] == "fail" else None,
                reason=f"Synthetic {outcomes[case.id]} for comparison verification.",
                response=replies[case.id][0] if case.id in replies else None,
                trace=replies[case.id][1] if case.id in replies else AnswerTrace(),
            )
            for case in suite.cases
        ]
    )


def _write_run(path, docs, suite, outcomes, replies=None):
    path.mkdir()
    shutil.copytree(docs, path / "sources")
    definition = AgentDefinition(
        system_prompt="Synthetic factory fixture.",
        tool_ids=["current_date"],
        retrieval=RetrievalSettings(top_k=6),
        sources=source_manifest(load_corpus(path / "sources")),
    )
    write_json(path / "agent.json", definition)
    write_json(path / "evals.json", suite)
    write_json(path / "report.json", {"selected_revision": "original"})
    write_json(
        path / "scorecards.json",
        [
            {
                "revision": "original",
                "scorecard": _score(suite, outcomes, replies).model_dump(mode="json"),
            }
        ],
    )
    path.joinpath("brief.md").write_text("Internal synthetic policy comparison.", encoding="utf-8")
    return definition


def _policy_fixture(tmp_path: Path):
    docs = tmp_path / "original-docs"
    docs.mkdir()
    changed = "Presenters check in 10 minutes early."
    stable = "Presenters add the show label to each log."
    history = "Routine recordings are retained for 30 days."
    docs.joinpath("show.txt").write_text(f"{changed}\n{stable}\n", encoding="utf-8")
    docs.joinpath("history.txt").write_text(history + "\n", encoding="utf-8")
    corpus = load_corpus(docs)
    cases = [
        _case(corpus, "checkin", "show.txt", changed),
        _case(corpus, "show-label", "show.txt", stable),
        _case(corpus, "archive", "history.txt", history),
    ]
    return docs, EvalSuite(cases=cases, sources=source_manifest(corpus))


def test_supplied_synthetic_baseline_is_paired_by_frozen_case_id(tmp_path, monkeypatch):
    docs, suite = _policy_fixture(tmp_path)
    original = tmp_path / "factory"
    definition = _write_run(
        original, docs, suite, {"checkin": "pass", "show-label": "pass", "archive": "pass"}
    )
    supplied = tmp_path / "synthetic-baseline.md"
    supplied.write_text("# Synthetic test prompt, generated for verification.\n", encoding="utf-8")
    supplied_text = supplied.read_text(encoding="utf-8").strip()
    model = SimpleNamespace(model_id="local-test-model", provider="ollama")

    def evaluate(candidate, corpus, chosen_model, frozen_suite, *, on_case):
        assert chosen_model is model
        assert frozen_suite == suite
        assert candidate.retrieval == definition.retrieval
        assert candidate.tool_ids == definition.tool_ids
        assert source_manifest(corpus) == definition.sources
        if candidate.system_prompt == definition.system_prompt:
            card = _score(suite, {"checkin": "pass", "show-label": "fail", "archive": "pass"})
            for case in card.results:
                on_case(case)
            return card
        assert candidate.system_prompt == supplied_text
        card = _score(suite, {"checkin": "fail", "show-label": "pass", "archive": "pass"})
        for case in reversed(card.results):
            on_case(case)
        return card.model_copy(update={"results": list(reversed(card.results))})

    monkeypatch.setattr(comparisons, "evaluate_suite", evaluate)
    out = tmp_path / "comparison"
    report = comparisons.compare_baseline(original, supplied, out, model=model)
    assert report["status"] == "completed"
    assert report["kind"] == "supplied_prompt_vs_factory"
    assert report["provider"] == "ollama"
    assert report["model_id"] == "local-test-model"
    assert report["archived_factory_model_id"] == definition.model_id
    assert report["archived_factory_passed"] == 3
    assert report["factory_passed"] == 2
    assert report["factory_only"] == ["checkin"]
    assert report["supplied_only"] == ["show-label"]
    assert [item["case_id"] for item in report["paired"]] == ["checkin", "show-label", "archive"]
    assert (
        report["frozen_suite_sha256"]
        == hashlib.sha256((original / "evals.json").read_bytes()).hexdigest()
    )
    assert "Synthetic test prompt" in out.joinpath("supplied-prompt.md").read_text(encoding="utf-8")
    trace = json.loads(out.joinpath("traces", "show-label.json").read_text(encoding="utf-8"))
    assert trace["outcome"] == "pass"
    factory_trace = out / "traces" / "factory" / "show-label.json"
    assert json.loads(factory_trace.read_text(encoding="utf-8"))["outcome"] == "fail"


@pytest.mark.parametrize("model_name", [None, "local-review-model"])
def test_regression_cli_allows_a_local_model_override(tmp_path, monkeypatch, model_name):
    run, docs, out = (tmp_path / name for name in ("factory", "docs", "regression"))

    def regression(original, changed, destination, *, options, model, progress):
        assert (original, changed, destination) == (run, docs, out)
        if model_name is None:
            assert model is None
        else:
            assert isinstance(model, cli.OllamaModel)
            assert model.model_id == model_name
        return {"status": "completed"}

    monkeypatch.setattr(cli, "regression", regression)
    args = ["regression", "--run", str(run), "--docs", str(docs), "--out", str(out)]
    if model_name is not None:
        args.extend(["--model", model_name])
    assert cli.main(args) == 0


def test_regression_separates_obsolete_evidence_and_real_failures(tmp_path, monkeypatch):
    docs, suite = _policy_fixture(tmp_path)
    original = tmp_path / "factory"
    _write_run(original, docs, suite, {"checkin": "pass", "show-label": "pass", "archive": "pass"})
    changed = tmp_path / "changed-docs"
    shutil.copytree(docs, changed)
    show = changed / "show.txt"
    show.write_text(
        show.read_text(encoding="utf-8").replace("10 minutes", "20 minutes"), encoding="utf-8"
    )
    model = object()

    def rebuild(brief, accepted_docs, out, chosen_model, *, options, frozen_suite, progress):
        assert brief.strip() == "Internal synthetic policy comparison."
        assert chosen_model is model
        assert accepted_docs == changed
        assert frozen_suite == suite
        _write_run(
            out,
            changed,
            frozen_suite,
            {"checkin": "fail", "show-label": "fail", "archive": "unscored"},
        )
        return RunResult(out, "completed", "quality_target_unmet", {})

    monkeypatch.setattr(comparisons, "build_run", rebuild)
    out = tmp_path / "regression"
    report = comparisons.regression(original, changed, out, model=model)
    assert report["status"] == "completed"
    assert set(report["source_changes"]) == {"show.txt"}
    assert (
        report["source_changes"]["show.txt"]["before"]
        != report["source_changes"]["show.txt"]["after"]
    )
    assert report["stale_expected_evidence"] == {
        "checkin": [{"source_path": "show.txt", "quote": "Presenters check in 10 minutes early."}]
    }
    assert report["regressions"] == ["show-label"]
    assert report["newly_unscored"] == ["archive"]
    assert "source_authority_changes" not in report
    assert json.loads(out.joinpath("regression.json").read_text(encoding="utf-8")) == report


def _governed_fixture(tmp_path, vessels=()):
    docs = tmp_path / "catalogue-docs"
    docs.mkdir()
    header = "part_number,description,unit,currency,unit_price\n"
    docs.joinpath("catalogue-v1.csv").write_text(header + "SP-042,Sea fixture,each,USD,120\n")
    docs.joinpath("catalogue-v2.csv").write_text(header + "SP-042,Sea fixture,each,USD,135\n")
    docs.joinpath("purchasing.txt").write_text(
        "Obtain written approval before placing an order.\n"
        "Multiply the catalogue unit price by the requested quantity to calculate the quote subtotal.\n"
    )
    policy = {
        "schema_version": 1,
        "as_of": "2026-11-27",
        "purchasing_policy": "purchasing.txt",
        "catalogues": [
            {
                "path": f"catalogue-v{index}.csv",
                "supplier": "Example Marine",
                "revision": str(index),
                "status": status,
                "effective_from": "2026-11-01",
                "vessels": list(vessels),
            }
            for index, status in enumerate(("approved", "superseded"), start=1)
        ],
    }
    write_json(docs / "forgeai-sources.json", policy)
    corpus = load_corpus(docs)
    vessel = f" for vessel {vessels[0]}" if vessels else ""
    cases = [
        _case(corpus, "part-quote", "catalogue-v1.csv", "unit_price: 120").model_copy(
            update={"question": f"Quote 3 units of SP-042{vessel}"}
        ),
        _case(
            corpus, "approval", "purchasing.txt", "Obtain written approval before placing an order."
        ),
    ]
    suite = EvalSuite(cases=cases, sources=source_manifest(corpus))
    return docs, suite, policy


def _quote_reply(corpus, catalogue_path, total):
    ids = {doc.path: doc.id for doc in corpus.documents}
    rows = {chunk.document_id: chunk for chunk in corpus.governed_chunks}
    proof = next(chunk for chunk in corpus.chunks if chunk.document_id == ids["purchasing.txt"])
    chosen = ((catalogue_path, rows[ids[catalogue_path]]), ("purchasing.txt", proof))
    response = ChatResponse(
        status="answer",
        text=f"Quote total: USD {total}.",
        citations=[chunk.id for _, chunk in chosen],
    )
    return _reply_trace(response, chosen)


def _reply_trace(response, chosen):
    trace = AnswerTrace(
        evidence=[
            AnswerEvidence(
                chunk_id=chunk.id,
                document_id=chunk.document_id,
                source_path=path,
                locator=chunk.locator,
                text=chunk.text,
            )
            for path, chunk in chosen
        ]
    )
    return response, trace


def test_regression_tracks_catalogue_approval_and_stale_price_expectation(tmp_path, monkeypatch):
    docs, suite, policy = _governed_fixture(tmp_path)
    original = tmp_path / "factory"
    _write_run(
        original,
        docs,
        suite,
        {"part-quote": "pass", "approval": "pass"},
        {"part-quote": _quote_reply(load_corpus(docs), "catalogue-v1.csv", 360)},
    )
    updated = tmp_path / "approved-update"
    shutil.copytree(docs, updated)
    policy["catalogues"][0]["status"] = "superseded"
    policy["catalogues"][1]["status"] = "approved"
    write_json(updated / "forgeai-sources.json", policy)
    new_reply = _quote_reply(load_corpus(updated), "catalogue-v2.csv", 405)

    def rebuild(brief, accepted_docs, out, chosen_model, *, options, frozen_suite, progress):
        assert accepted_docs == updated and frozen_suite == suite
        _write_run(
            out,
            updated,
            suite,
            {"part-quote": "fail", "approval": "fail"},
            {"part-quote": new_reply},
        )
        return RunResult(out, "completed", "regression_evaluated", {})

    monkeypatch.setattr(comparisons, "build_run", rebuild)
    out = tmp_path / "regression"
    report = comparisons.regression(original, updated, out, model=object())
    assert set(report["source_changes"]) == {"forgeai-sources.json"}
    authorities = report["source_authority_changes"]["catalogues"]
    assert authorities["catalogue-v1.csv"]["after"]["status"] == "superseded"
    assert authorities["catalogue-v2.csv"]["after"]["applicable_as_of"] is True
    impacts = report["source_case_impacts"]
    assert list(impacts) == ["part-quote"]
    impact = impacts["part-quote"]
    assert impact["changed_sources"] == ["catalogue-v1.csv", "catalogue-v2.csv"]
    assert impact["before"][0]["unit_price"] == "120"
    assert impact["after"][0]["unit_price"] == "135"
    assert impact["after"][0]["source_path"] == "catalogue-v2.csv"
    assert impact["unit_price_changed"] is True
    assert impact["before_response"]["text"] == "Quote total: USD 360."
    assert impact["after_response"]["text"] == "Quote total: USD 405."
    stale = report["stale_quote_expectations"]["part-quote"]
    assert len(stale) == 1
    assert stale[0]["reason"] == "prior_catalogue_no_longer_applicable"
    assert stale[0]["quote"] == "unit_price: 120"
    assert report["stale_expected_evidence"] == {}
    assert report["paired"][0]["after"] == "fail"
    assert report["regressions"] == ["approval"]
    assert json.loads((out / "regression.json").read_text()) == report


@pytest.mark.parametrize(("price", "stale"), [("120.00", False), ("120.25", True)])
def test_regression_checks_decimal_changes_in_an_approved_row(tmp_path, price, stale):
    docs, suite, _ = _governed_fixture(tmp_path)
    before = load_corpus(docs)
    updated = tmp_path / "updated-catalogue"
    shutil.copytree(docs, updated)
    path = updated / "catalogue-v1.csv"
    path.write_text(path.read_text().replace(",120\n", f",{price}\n"))
    after = load_corpus(updated)
    outcomes = {"part-quote": "pass", "approval": "pass"}
    report = comparisons._catalogue_regression(
        before,
        after,
        suite,
        _score(suite, outcomes, {"part-quote": _quote_reply(before, path.name, 360)}),
        _score(suite, outcomes, {"part-quote": _quote_reply(after, path.name, Decimal(price) * 3)}),
        {path.name},
    )
    assert report["source_case_impacts"]["part-quote"]["changed_sources"] == [path.name]
    assert report["source_case_impacts"]["part-quote"]["unit_price_changed"] is stale
    expectations = report["stale_quote_expectations"]
    if stale:
        assert expectations["part-quote"][0]["reason"] == "prior_catalogue_excerpt_changed"
    else:
        assert not expectations


@pytest.mark.parametrize("verified", [True, False])
def test_regression_separates_a_catalogue_choice_from_a_regression(tmp_path, monkeypatch, verified):
    docs, suite, policy = _governed_fixture(tmp_path)
    original = tmp_path / "factory"
    before = load_corpus(docs)
    _write_run(
        original,
        docs,
        suite,
        {"part-quote": "pass", "approval": "pass"},
        {"part-quote": _quote_reply(before, "catalogue-v1.csv", 360)},
    )
    updated = tmp_path / "competing-approved-revisions"
    shutil.copytree(docs, updated)
    policy["catalogues"][1]["status"] = "approved"
    write_json(updated / "forgeai-sources.json", policy)
    after = load_corpus(updated)
    quote_case = suite.cases[0]
    plan = prepare_purchase_quote(quote_case.question, ToolRegistry(after, ()))
    assert plan is not None and plan.response is not None and plan.response.status == "clarify"
    assert len(plan.evidence) == 2
    paths = {doc.id: doc.path for doc in after.documents}
    response = (
        plan.response
        if verified
        else plan.response.model_copy(update={"text": "An unrelated clarification?"})
    )
    reply = _reply_trace(response, [(paths[chunk.document_id], chunk) for chunk in plan.evidence])

    def rebuild(brief, accepted_docs, out, chosen_model, *, options, frozen_suite, progress):
        _write_run(
            out, updated, suite, {"part-quote": "fail", "approval": "fail"}, {"part-quote": reply}
        )
        return RunResult(out, "completed", "regression_evaluated", {})

    monkeypatch.setattr(comparisons, "build_run", rebuild)
    report = comparisons.regression(original, updated, tmp_path / "regression", model=object())
    price = report["source_case_impacts"]["part-quote"]
    assert price["unit_price_changed"] is None
    assert {row["unit_price"] for row in price["after"]} == {"120", "135"}
    assert report["paired"][0]["after"] == "fail"
    if verified:
        assert (
            report["stale_quote_expectations"]["part-quote"][0]["reason"]
            == "quote_now_requires_catalogue_choice"
        )
        assert report["regressions"] == ["approval"]
    else:
        assert report["stale_quote_expectations"] == {}
        assert report["regressions"] == ["part-quote", "approval"]


@pytest.mark.parametrize(
    ("vessels", "scope_changed"), [(["mv east", "mv dusk"], False), (["MV East"], True)]
)
def test_regression_compares_vessel_scope_by_set_and_case(tmp_path, vessels, scope_changed):
    docs, suite, policy = _governed_fixture(tmp_path, ("MV Dusk", "MV East"))
    before = load_corpus(docs)
    policy["catalogues"][0]["vessels"] = vessels
    write_json(docs / "forgeai-sources.json", policy)
    after = load_corpus(docs)
    outcomes = {"part-quote": "pass", "approval": "pass"}
    report = comparisons._catalogue_regression(
        before,
        after,
        suite,
        _score(suite, outcomes),
        _score(suite, outcomes),
        {"forgeai-sources.json"},
    )
    assert bool(report["source_authority_changes"]["catalogues"]) is scope_changed
    stale = report["stale_quote_expectations"]
    if scope_changed:
        assert stale["part-quote"][0]["reason"] == "prior_catalogue_vessel_scope_changed"
    else:
        assert not stale and not report["source_case_impacts"]


def test_regression_reports_incomplete_governed_replay_without_case_verdicts(tmp_path, monkeypatch):
    docs, suite, _ = _governed_fixture(tmp_path)
    original = tmp_path / "factory"
    _write_run(original, docs, suite, {"part-quote": "pass", "approval": "pass"})
    out = tmp_path / "regression"

    def rebuild(*args, **kwargs):
        out.mkdir()
        return RunResult(out, "incomplete", "token_budget", {})

    monkeypatch.setattr(comparisons, "build_run", rebuild)
    report = comparisons.regression(original, docs, out, model=object())
    assert report == {"status": "incomplete", "stop_reason": "token_budget"}
    assert json.loads((out / "regression.json").read_text()) == report
