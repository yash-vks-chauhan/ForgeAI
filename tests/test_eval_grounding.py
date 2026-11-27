"""Source-first anchor and cross-document checks without inference."""

from pathlib import Path

import pytest

from forgeai.documents import load_corpus
from forgeai.eval_grounding import SourceGrounding
from forgeai.evalset import EvalCase, ExpectedFact, FactEvidence
from forgeai.tool_evaluation import ToolExpectation


def _case(corpus, case_id, question, source_path, quote, *, drafted="Drafted answer."):
    document = next(item for item in corpus.documents if item.path == source_path)
    chunk = next(
        item for item in corpus.chunks if item.document_id == document.id and quote in item.text
    )
    return EvalCase(
        id=case_id,
        question=question,
        category="single",
        expected_status="answer",
        expectation=drafted,
        facts=[
            ExpectedFact(
                text=drafted,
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


def test_canonical_answer_keeps_negation_from_complete_source(tmp_path: Path):
    (tmp_path / "rules.txt").write_text(
        "Visitor passholders cannot enter the control room after dark.",
        encoding="utf-8",
    )
    corpus = load_corpus(tmp_path)
    case = _case(
        corpus,
        "single-1",
        "Can visitors enter the control room after dark?",
        "rules.txt",
        "enter the control room",
        drafted="Visitors can enter after dark.",
    )

    gold = SourceGrounding(corpus).canonicalize(case)
    assert gold.facts[0].text == "Visitor passholders cannot enter the control room after dark."
    assert gold.facts[0].evidence[0].quote == gold.facts[0].text
    assert "Visitors can enter" not in gold.expectation


def test_canonical_quote_reanchors_a_complete_clause_in_overlap(tmp_path: Path):
    sentence = (
        "The document desk accepts sealed donations only by a manager who checks "
        "the intake slip before storage."
    )
    (tmp_path / "rules.txt").write_text(
        ("background " * 20).strip() + "\n\n" + sentence,
        encoding="utf-8",
    )
    corpus = load_corpus(tmp_path, chunk_words=30, overlap_words=20)
    case = _case(
        corpus,
        "single-1",
        "Who can submit a sealed donation?",
        "rules.txt",
        "accepts sealed donations only",
    )

    initial = case.facts[0].evidence[0]
    final = SourceGrounding(corpus).canonicalize(case).facts[0].evidence[0]
    assert initial.chunk_id != final.chunk_id
    assert final.quote == sentence
    assert any(chunk.id == final.chunk_id and sentence in chunk.text for chunk in corpus.chunks)


def test_full_source_coverage_survives_chunk_boundaries_and_rejects_partial_numbers(tmp_path):
    quote = " ".join(f"policyword{number}" for number in range(35))
    (tmp_path / "rules.txt").write_text(
        ("preamble " * 13) + quote + ".\n\nReturn the form in 14 days.",
        encoding="utf-8",
    )
    corpus = load_corpus(tmp_path, chunk_words=30, overlap_words=5)
    source_id = corpus.documents[0].id
    assert not any(quote in chunk.text for chunk in corpus.chunks)

    grounding = SourceGrounding(corpus)
    assert grounding.is_present(source_id, quote)
    assert grounding.is_present(source_id, "14 days")
    assert not grounding.is_present(source_id, "4 days")


def test_duplicate_detection_accepts_nested_quotes_but_keeps_distinct_values(tmp_path):
    (tmp_path / "rules.txt").write_text(
        "Bring form A within 4 days. Bring form B within 14 days.",
        encoding="utf-8",
    )
    corpus = load_corpus(tmp_path)
    a = _case(corpus, "a", "When is A due?", "rules.txt", "Bring form A within 4 days.")
    repeated = _case(corpus, "b", "Deadline for the form A?", "rules.txt", "form A within 4 days")
    b = _case(corpus, "c", "When is B due?", "rules.txt", "Bring form B within 14 days.")

    assert SourceGrounding.same_facts(a, repeated)
    assert not SourceGrounding.same_facts(a, b)


def test_paired_cross_cases_prioritize_related_sources_and_keep_stable_ids(tmp_path):
    (tmp_path / "operations.md").write_text(
        "The launch gate opens at 08:00. The storage room is checked at noon.",
        encoding="utf-8",
    )
    (tmp_path / "closing.md").write_text(
        "The launch gate closes at 18:00. Hallway lights use the east controller.",
        encoding="utf-8",
    )
    corpus = load_corpus(tmp_path)
    singles = [
        _case(corpus, "open", "When does the launch gate open?", "operations.md", "opens at 08:00"),
        _case(corpus, "close", "When does the launch gate close?", "closing.md", "closes at 18:00"),
        _case(
            corpus, "store", "When is the storage room checked?", "operations.md", "checked at noon"
        ),
        _case(
            corpus,
            "light",
            "Which controller runs the hallway lights?",
            "closing.md",
            "the east controller",
        ),
    ]

    singles = [
        case.model_copy(
            update={"tool_expectation": ToolExpectation(forbidden_tools=["calculator"])}
        )
        for case in singles
    ]
    grounding = SourceGrounding(corpus)
    first = grounding.pair_cross_cases(singles, limit=1)[0]
    assert first == grounding.pair_cross_cases(reversed(singles), limit=1)[0]
    assert first.category == "cross" and first.expected_status == "answer"
    assert first.tool_expectation is None
    assert "launch gate open" in first.question and "launch gate close" in first.question
    assert {reference.source_path for fact in first.facts for reference in fact.evidence} == {
        "operations.md",
        "closing.md",
    }
    assert grounding.is_genuinely_cross(first)
    assert first not in grounding.pair_cross_cases(singles, limit=2, existing=[first])


def test_cross_pair_refuses_a_single_document_covering_both_facts(tmp_path):
    shared = "The launch gate opens at 08:00."
    closing = "The launch gate closes at 18:00."
    (tmp_path / "operating.md").write_text(shared, encoding="utf-8")
    (tmp_path / "shifts.md").write_text(f"{shared}\n\n{closing}", encoding="utf-8")
    corpus = load_corpus(tmp_path)
    start = _case(corpus, "start", "When does the gate open?", "operating.md", shared)
    stop = _case(corpus, "stop", "When does the gate close?", "shifts.md", closing)

    assert SourceGrounding(corpus).pair_cross_cases([start, stop]) == []


def test_forged_anchor_cannot_become_gold(tmp_path):
    (tmp_path / "notes.md").write_text("Request a paper form at the counter.", encoding="utf-8")
    corpus = load_corpus(tmp_path)
    case = _case(corpus, "single", "Where is the form?", "notes.md", "at the counter")
    case.facts[0].evidence[0].source_sha256 = "unverified"

    with pytest.raises(ValueError, match="declared anchor"):
        SourceGrounding(corpus).canonicalize(case)
