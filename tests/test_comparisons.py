"""Comparison regressions using synthetic traces and no model calls."""

import hashlib
import json
import shutil
from pathlib import Path
from types import SimpleNamespace

from forgeai import comparisons
from forgeai.contracts import AgentDefinition, RetrievalSettings
from forgeai.documents import load_corpus
from forgeai.evalset import EvalCase, EvalSuite, ExpectedFact, FactEvidence
from forgeai.factory import source_manifest
from forgeai.judge import CaseResult, summarize_results
from forgeai.pipeline import RunResult, write_json
from forgeai.runtime import AnswerTrace


def _case(corpus, case_id, source_path, quote):
    document = next(document for document in corpus.documents if document.path == source_path)
    chunk = next(chunk for chunk in corpus.chunks if chunk.document_id == document.id)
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


def _score(suite, outcomes):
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
                trace=AnswerTrace(),
            )
            for case in suite.cases
        ]
    )


def _write_run(path, docs, suite, outcomes):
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
        [{"revision": "original", "scorecard": _score(suite, outcomes).model_dump(mode="json")}],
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
    assert json.loads(out.joinpath("regression.json").read_text(encoding="utf-8")) == report
