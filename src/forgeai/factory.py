"""Turn a brief and document evidence into an agent definition."""

import json
import re
from collections import Counter
from collections.abc import Callable, Iterable

from forgeai.contracts import (
    AgentDefinition,
    AgentDraft,
    Clarification,
    CoverageDecision,
    CoverageReview,
    IntakeDraft,
    Requirements,
    SkippedInput,
    Source,
    ToolNeed,
    ToolSelection,
    TopicAssessment,
    VerifiedExcerpt,
)
from forgeai.documents import Chunk, Corpus, find_exact_excerpt
from forgeai.model import ModelClient, ModelError, read_prompt

MAX_EVIDENCE_CHARS = 12_000
COVERAGE_BATCH_SIZE = 4
LIVE_TOOL_INTENT = {
    "current_date": re.compile(
        r"\b(?:today|current date|what day is it|what date is it|the date now)\b", re.I
    ),
    "weather_forecast": re.compile(
        r"\b(?:weather|forecast|current temperature|live precipitation)\b", re.I
    ),
}


def source_manifest(corpus: Corpus) -> list[Source]:
    return [
        Source(id=document.id, path=document.path, sha256=document.sha256, kind=document.kind)
        for document in corpus.documents
    ]


def _evidence(candidates: Iterable[Chunk]) -> list[dict[str, str]]:
    selected: list[dict[str, str]] = []
    seen: set[str] = set()
    remaining = MAX_EVIDENCE_CHARS
    for chunk in candidates:
        if chunk.id in seen:
            continue
        end = min(len(chunk.text), remaining)
        if end < min(len(chunk.text), 100):
            break
        selected.append({"chunk_id": chunk.id, "locator": chunk.locator, "text": chunk.text[:end]})
        seen.add(chunk.id)
        remaining -= end
    return selected


def _survey(corpus: Corpus, query: str) -> list[Chunk]:
    first_chunks: dict[str, Chunk] = {}
    for chunk in corpus.chunks:
        first_chunks.setdefault(chunk.document_id, chunk)
    return [*corpus.search(query, top_k=12), *first_chunks.values()]


def _interview(questions: list[str], ask: Callable[[str], str] | None) -> list[Clarification]:
    clarifications = []
    for question in dict.fromkeys(questions):
        answer = None
        if ask is not None:
            try:
                answer = ask(question).strip() or None
            except EOFError:
                ask = None
        clarifications.append(Clarification(question=question, answer=answer))
    return clarifications


def _assess_topics(
    topics: list[str], corpus: Corpus, model: ModelClient, *, recheck: bool = True
) -> list[TopicAssessment]:
    query = " ".join(topics)
    matches = [corpus.search(topic, top_k=4) for topic in topics]
    topic_chunks = [group[index] for index in range(4) for group in matches if len(group) > index]
    evidence = _evidence([*topic_chunks, *_survey(corpus, query)])
    evidence_by_ref = {f"E{number}": item for number, item in enumerate(evidence, 1)}
    content = {
        "topics": [
            {"topic_number": index, "topic": topic} for index, topic in enumerate(topics, 1)
        ],
        "excerpts": [
            {"chunk_id": ref, "locator": item["locator"], "text": item["text"]}
            for ref, item in evidence_by_ref.items()
        ],
    }
    prompt = read_prompt("coverage" if recheck else "coverage_recheck")
    try:
        review = model.generate(CoverageReview, system=prompt, user=json.dumps(content))
    except ModelError as error:
        if str(error) != "Model returned invalid CoverageReview after two attempts.":
            raise
        if len(topics) > 1:
            return [
                result
                for topic in topics
                for result in _assess_topics([topic], corpus, model, recheck=False)
            ]
        try:
            decision = model.generate(
                CoverageDecision,
                system=prompt + "\nReturn only the coverage decision for topic 1.",
                user=json.dumps(content),
            )
        except ModelError as fallback_error:
            if str(fallback_error) != "Model returned invalid CoverageDecision after two attempts.":
                raise
            return [
                TopicAssessment(
                    topic=topics[0],
                    status="unsupported",
                    reason="The model did not return a usable coverage decision.",
                    evidence=[],
                )
            ]
        review = CoverageReview(topics=[decision])
    texts = {ref: item["text"] for ref, item in evidence_by_ref.items()}
    chunks = {chunk.id: chunk for chunk in corpus.chunks}
    paths = {doc.id: doc.path for doc in corpus.documents}
    counts = Counter(decision.topic_number for decision in review.topics)
    decisions = {decision.topic_number: decision for decision in review.topics}
    assessments = []
    for number, topic in enumerate(topics, 1):
        decision = decisions.get(number)
        if decision is None or counts[number] != 1:
            assessments.append(
                TopicAssessment(
                    topic=topic,
                    status="unsupported",
                    reason="Coverage was not resolved.",
                    evidence=[],
                )
            )
            continue
        resolved = [
            find_exact_excerpt(texts.get(quote.chunk_id, ""), quote.quote)
            for quote in decision.evidence
        ]
        citations_valid = bool(resolved) and all(resolved)
        supported = decision.supported and citations_valid
        reason = decision.reason
        if decision.supported and not citations_valid:
            reason = "The coverage decision did not provide verifiable quotes from the sources."
        verified = []
        if supported:
            for quote, exact in zip(decision.evidence, resolved, strict=True):
                chunk = chunks[evidence_by_ref[quote.chunk_id]["chunk_id"]]
                verified.append(
                    VerifiedExcerpt(
                        chunk_id=chunk.id,
                        quote=exact or quote.quote,
                        source_path=paths[chunk.document_id],
                        locator=chunk.locator,
                    )
                )
        assessments.append(
            TopicAssessment(
                topic=topic,
                status="supported" if supported else "unsupported",
                reason=reason,
                evidence=verified,
            )
        )
    if recheck:
        for index, assessment in enumerate(assessments):
            if assessment.status == "unsupported":
                focused = _assess_topics([assessment.topic], corpus, model, recheck=False)[0]
                if focused.status == "supported":
                    assessments[index] = focused
    return assessments


def _select_tools(
    brief: str, assessments: list[TopicAssessment], corpus: Corpus, model: ModelClient
) -> list[ToolNeed]:
    supported = [item.topic for item in assessments if item.status == "supported"]
    if not supported:
        return []
    context = {
        "brief": brief,
        "supported_topics": [
            {"topic_number": number, "topic": topic} for number, topic in enumerate(supported, 1)
        ],
        "csv_sources": [
            {"path": doc.path, "columns": list(doc.columns)}
            for doc in corpus.documents
            if doc.id in corpus.csv_rows
        ],
    }
    selection = model.generate(
        ToolSelection, system=read_prompt("select_tools"), user=json.dumps(context)
    )
    tools: dict[str, ToolNeed] = {}
    for tool in selection.tool_needs:
        if tool.topic_number > len(supported):
            continue
        if tool.tool_id == "csv_lookup" and not corpus.csv_rows:
            continue
        intent = LIVE_TOOL_INTENT.get(tool.tool_id)
        if intent is not None and intent.search(brief) is None:
            continue
        tools.setdefault(
            tool.tool_id,
            ToolNeed(
                tool_id=tool.tool_id,
                reason=f"{supported[tool.topic_number - 1]}: {tool.reason}",
            ),
        )
    return list(tools.values())


def collect_requirements(
    brief: str, corpus: Corpus, model: ModelClient, *, ask: Callable[[str], str] | None = None
) -> Requirements:
    sources = source_manifest(corpus)
    skipped = [SkippedInput(path=issue.path, reason=issue.reason) for issue in corpus.issues]
    if not corpus.chunks:
        return Requirements(
            brief=brief,
            scope=brief,
            audience="Unspecified",
            tone="Unspecified",
            must_answer_topics=[],
            must_refuse_topics=[],
            topics=[],
            clarifications=[],
            assumptions=["The corpus did not contain usable evidence."],
            tools=[],
            sources=sources,
            skipped_inputs=skipped,
        )

    content = {
        "brief": brief,
        "documents": [
            {"id": doc.id, "path": doc.path, "kind": doc.kind, "columns": list(doc.columns)}
            for doc in corpus.documents
        ],
        "excerpts": _evidence(_survey(corpus, brief)),
    }
    prompt = read_prompt("intake")
    draft = model.generate(IntakeDraft, system=prompt, user=json.dumps(content))
    clarifications = _interview(draft.clarifying_questions, ask)
    if any(item.answer for item in clarifications):
        content["clarifications"] = [item.model_dump() for item in clarifications if item.answer]
        draft = model.generate(IntakeDraft, system=prompt, user=json.dumps(content))
    topics = list(dict.fromkeys(draft.must_answer_topics))
    assessments = [
        assessment
        for start in range(0, len(topics), COVERAGE_BATCH_SIZE)
        for assessment in _assess_topics(topics[start : start + COVERAGE_BATCH_SIZE], corpus, model)
    ]
    assumptions = [
        f"No answer was supplied for: {item.question} Proceed using only available evidence."
        for item in clarifications
        if item.answer is None
    ]
    return Requirements(
        brief=brief,
        scope=draft.scope,
        audience=draft.audience,
        tone=draft.tone,
        must_answer_topics=topics,
        must_refuse_topics=draft.must_refuse_topics,
        topics=assessments,
        clarifications=clarifications,
        assumptions=assumptions,
        tools=_select_tools(brief, assessments, corpus, model),
        sources=sources,
        skipped_inputs=skipped,
    )


def generate_definition(
    requirements: Requirements, model: ModelClient, *, model_id: str
) -> AgentDefinition:
    supported = [topic.topic for topic in requirements.topics if topic.status == "supported"]
    if not supported:
        raise ValueError("An agent definition requires at least one supported topic.")
    excluded = [topic.topic for topic in requirements.topics if topic.status == "unsupported"]
    context = {
        "requester_brief": requirements.brief,
        "scope": requirements.scope,
        "audience": requirements.audience,
        "tone": requirements.tone,
        "supported_topics": supported,
        "excluded_topics": excluded + requirements.must_refuse_topics,
        "assumptions": requirements.assumptions,
        "tools": [tool.model_dump() for tool in requirements.tools],
        "source_count": len(requirements.sources),
    }
    draft = model.generate(AgentDraft, system=read_prompt("generate"), user=json.dumps(context))
    # Preserve these requirements even if the generated prose loses a scope restriction.
    scope_rules = json.dumps(
        {
            "supported_topics": supported,
            "excluded_topics": context["excluded_topics"],
        }
    )
    return AgentDefinition(
        system_prompt=f"{draft.system_prompt}\n\nScope restrictions from intake:\n{scope_rules}",
        retrieval=draft.retrieval,
        tool_ids=[tool.tool_id for tool in requirements.tools],
        sources=requirements.sources,
        model_id=model_id,
    )


def recheck_requirements(
    original: Requirements, edited: Requirements, corpus: Corpus, model: ModelClient
) -> Requirements:
    topics = list(
        dict.fromkeys(topic.strip() for topic in edited.must_answer_topics if topic.strip())
    )
    if not topics or len(topics) > 16 or len(edited.must_refuse_topics) > 16:
        raise ValueError("The review must contain 1–16 answer topics and up to 16 refusal topics.")
    assessments = [
        assessment
        for start in range(0, len(topics), COVERAGE_BATCH_SIZE)
        for assessment in _assess_topics(topics[start : start + COVERAGE_BATCH_SIZE], corpus, model)
    ]
    refusals = list(
        dict.fromkeys(topic.strip() for topic in edited.must_refuse_topics if topic.strip())
    )
    reviewed_brief = json.dumps(
        {
            "scope": edited.scope,
            "audience": edited.audience,
            "tone": edited.tone,
            "must_answer_topics": topics,
            "must_refuse_topics": refusals,
        }
    )
    return original.model_copy(
        update={
            "scope": edited.scope,
            "audience": edited.audience,
            "tone": edited.tone,
            "must_answer_topics": topics,
            "must_refuse_topics": refusals,
            "topics": assessments,
            "tools": _select_tools(reviewed_brief, assessments, corpus, model),
        }
    )
