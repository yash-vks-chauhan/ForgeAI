import json
import shutil
from pathlib import Path

import pytest

from forgeai import cli, evalset
from forgeai.contracts import AgentDefinition, ChatResponse, Requirements, ToolNeed, TopicAssessment
from forgeai.documents import SOURCE_POLICY_FILENAME, load_corpus
from forgeai.evalset import _governed_quote_cases
from forgeai.factory import _select_tools, source_manifest
from forgeai.pipeline import _snapshot, load_runtime
from forgeai.purchase_quote import purchase_pricing_evidence
from forgeai.runtime import ScopeDecision
from forgeai.tools import ToolRegistry

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "ship-spares"
QUOTE = "Quote 3 units of SP-042"
PROFILE = "Answer approved catalogue quotes and documented purchasing policies."


class ScopeModel:
    def __init__(self, allowed=True):
        self.allowed = allowed
        self.questions = []

    def generate(self, schema, *, system, user):
        assert schema is ScopeDecision
        self.questions.append(json.loads(user)["question"])
        return ScopeDecision(in_scope=self.allowed)


def _run(tmp_path, authority="original"):
    docs = shutil.copytree(EXAMPLE / "docs", tmp_path / "inputs")
    if authority != "original":
        shutil.copyfile(EXAMPLE / "authority" / f"{authority}.json", docs / SOURCE_POLICY_FILENAME)
    corpus = load_corpus(docs)
    run = tmp_path / "run"
    run.mkdir()
    _snapshot(docs, run, corpus)
    definition = AgentDefinition(
        system_prompt=PROFILE,
        tool_ids=["csv_lookup", "calculator"],
        sources=source_manifest(corpus),
    )
    path = run / "agent.json"
    path.write_text(definition.model_dump_json(), encoding="utf-8")
    return path


@pytest.mark.parametrize(
    ("authority", "revision", "file", "amount"),
    [
        ("original", "R1", "saltmere-r1.csv", "360"),
        ("approved-revision", "R2", "saltmere-r2.csv", "405"),
    ],
)
def test_saved_agent_prices_with_current_source_and_visible_citations(
    tmp_path, authority, revision, file, amount
):
    model = ScopeModel()
    runtime = load_runtime(_run(tmp_path, authority), model=model)

    answer, trace = runtime.answer_with_trace(QUOTE)

    assert answer.status == "answer"
    assert f"Catalogue revision: {revision}" in answer.text
    assert f"Quote subtotal: USD {amount}" in answer.text
    assert [(item.source_path, item.locator) for item in trace.evidence][0] == (file, "row 2")
    assert {item.source_path for item in trace.evidence} == {file, "purchasing-policy.md"}
    assert set(answer.citations) == {item.chunk_id for item in trace.evidence} | {"tool:calculator"}
    assert [item.tool_id for item in trace.tool_results] == ["csv_lookup", "calculator"]
    assert trace.tool_results[0].data["source_authority"]["revision"] == revision
    assert model.questions == [QUOTE]


def test_conflict_is_returned_before_tools_or_generic_answering(tmp_path, monkeypatch):
    runtime = load_runtime(_run(tmp_path, "unresolved"), model=ScopeModel())

    def unexpected(*_args):
        pytest.fail("The conflict path attempted to run a tool.")

    monkeypatch.setattr(ToolRegistry, "run", unexpected)
    answer, trace = runtime.answer_with_trace(QUOTE)

    assert answer.status == "clarify"
    assert "USD 120" in answer.text and "USD 135" in answer.text
    assert answer.citations == [item.chunk_id for item in trace.evidence]
    assert {item.source_path for item in trace.evidence} == {"saltmere-r1.csv", "saltmere-r2.csv"}
    assert trace.tool_results == []


def test_disallowed_quote_has_no_tools_or_source_rows(tmp_path, monkeypatch):
    runtime = load_runtime(_run(tmp_path), model=ScopeModel(allowed=False))

    def unexpected(*_args):
        pytest.fail("The quote ran tools before the scope decision.")

    monkeypatch.setattr(ToolRegistry, "run", unexpected)
    answer, trace = runtime.answer_with_trace(QUOTE)
    assert answer.status == "refuse"
    assert trace.stop_reason == "out_of_scope"
    assert not trace.evidence and not trace.tool_results


def test_managed_prices_and_planning_tools_stay_out_of_general_policy_chat(tmp_path):
    definition = _run(tmp_path, "unresolved")

    class PolicyModel:
        def generate(self, schema, *, system, user):
            assert schema is ChatResponse
            payload = json.loads(user)
            assert payload["tool_results"] == []
            assert all(
                not entry["source"].endswith((".csv", ".json")) for entry in payload["evidence"]
            )
            return ChatResponse(
                status="answer", text="Use the receiving register.", citations=["E1"]
            )

    result = load_runtime(definition, model=PolicyModel()).answer(
        "Which register handles receiving?"
    )
    assert result.status == "answer"


def test_authority_edit_requires_rebuilding_saved_agent(tmp_path):
    definition = _run(tmp_path)
    shutil.copyfile(
        EXAMPLE / "authority" / "approved-revision.json",
        definition.parent / "sources" / SOURCE_POLICY_FILENAME,
    )
    with pytest.raises(ValueError, match="snapshot changed"):
        load_runtime(definition, model=ScopeModel())


def test_governed_formula_anchor_survives_agent_retrieval_settings(tmp_path):
    docs = shutil.copytree(EXAMPLE / "docs", tmp_path / "inputs")
    policy = docs / "purchasing-policy.md"
    policy.write_text(f"{'Context ' * 75}.\n\n{policy.read_text()}", encoding="utf-8")
    original = load_corpus(docs)
    rechunked = load_corpus(docs, chunk_words=80, overlap_words=0)
    evidence = purchase_pricing_evidence(original)
    assert evidence is not None
    assert purchase_pricing_evidence(rechunked) == evidence


def test_cli_displays_governed_row_locator(tmp_path, monkeypatch, capsys):
    definition = _run(tmp_path)
    monkeypatch.setattr(
        cli, "load_runtime", lambda path, *, model: load_runtime(path, ScopeModel())
    )

    assert cli.main(["chat", "--definition", str(definition), "--question", QUOTE]) == 0
    output = capsys.readouterr().out
    assert "saltmere-r1.csv, row 2" in output
    assert "purchasing-policy.md, words" in output


def _quote_requirements(corpus):
    return Requirements(
        scope="Ship-spares purchasing",
        audience="Shore staff",
        tone="Concise",
        must_answer_topics=["Calculate quote subtotals"],
        must_refuse_topics=[],
        topics=[],
        clarifications=[],
        assumptions=[],
        skipped_inputs=[],
        sources=source_manifest(corpus),
        tools=[
            ToolNeed(tool_id="csv_lookup", reason="Approved row lookup."),
            ToolNeed(tool_id="calculator", reason="Verified quote subtotal."),
        ],
    )


def test_frozen_cross_cases_derive_expected_price_from_approved_input(tmp_path):
    definition = _run(tmp_path)
    corpus = load_runtime(definition, model=ScopeModel()).corpus
    cases = _governed_quote_cases(corpus, _quote_requirements(corpus))
    assert len(cases) == 2
    first = cases[0]
    assert (first.category, first.question) == ("cross", QUOTE)
    assert first.facts[1].text == "Quote subtotal: USD 360"
    anchors = {source.source_path for source in first.facts[1].evidence}
    assert anchors == {"saltmere-r1.csv", "purchasing-policy.md"}


def test_generated_quote_case_identifies_scoped_catalogue_and_priced_unit(tmp_path):
    docs = shutil.copytree(EXAMPLE / "docs", tmp_path / "inputs")
    manifest = docs / SOURCE_POLICY_FILENAME
    policy = json.loads(manifest.read_bytes())
    policy["catalogues"][0]["vessels"] = ["MV Lark"]
    manifest.write_text(json.dumps(policy), encoding="utf-8")
    catalogue = docs / "saltmere-r1.csv"
    catalogue.write_text(catalogue.read_text().replace(",each,", ",box,"), encoding="utf-8")
    corpus = load_corpus(docs)

    first, _ = _governed_quote_cases(corpus, _quote_requirements(corpus))

    assert first.question == "Quote 3 box of SP-042 from Saltmere Industrial for vessel MV Lark"
    assert first.facts[0].text == "Unit price: USD 120 per box"


def test_general_evaluation_passages_exclude_governed_rows_and_metadata(monkeypatch):
    class SawPassages(Exception):
        pass

    class Model:
        def generate(self, schema, *, system, user):
            payload = json.loads(user)
            assert payload["category"] == "ambiguous"
            assert payload["excerpts"]
            assert all(entry["source"].endswith(".md") for entry in payload["excerpts"])
            raise SawPassages

    monkeypatch.setattr(evalset, "CASE_COUNTS", {"ambiguous": 1})
    monkeypatch.setattr(evalset, "_source_pairs", lambda _passages: [])
    corpus = load_corpus(EXAMPLE / "docs")
    requirements = _quote_requirements(corpus)
    requirements.topics.append(
        TopicAssessment(
            topic="Approval routing and receiving records",
            status="supported",
            reason="Documented in the policies.",
            evidence=[],
        )
    )
    with pytest.raises(SawPassages):
        evalset.generate_suite(requirements, corpus, Model())


def test_factory_attaches_both_tools_only_for_governed_quote_task():
    class Model:
        def generate(self, schema, *, system, user):
            assert json.loads(user)["csv_sources"] == []
            return schema(tool_needs=[])

    topic = TopicAssessment(
        topic="Calculate quote subtotals",
        status="supported",
        reason="Documented formula.",
        evidence=[],
    )
    corpus = load_corpus(EXAMPLE / "docs")
    assert {item.tool_id for item in _select_tools(topic.topic, [topic], corpus, Model())} == {
        "csv_lookup",
        "calculator",
    }
    assert _select_tools("Explain the quote validity period", [topic], corpus, Model()) == []
