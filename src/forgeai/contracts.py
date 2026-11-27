"""Versioned data contracts shared by the factory, runtime, and evaluator."""

from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

NonEmpty = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
ToolId = Literal["csv_lookup", "calculator", "current_date", "weather_forecast"]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Source(Contract):
    id: str
    path: str
    sha256: str
    kind: str


class SkippedInput(Contract):
    path: str
    reason: str


class ToolNeed(Contract):
    tool_id: ToolId
    reason: NonEmpty


class ProposedTool(ToolNeed):
    topic_number: int = Field(ge=1)


class IntakeDraft(Contract):
    scope: NonEmpty
    audience: NonEmpty
    tone: NonEmpty
    must_answer_topics: list[NonEmpty] = Field(min_length=1, max_length=16)
    must_refuse_topics: list[NonEmpty] = Field(max_length=16)
    clarifying_questions: list[NonEmpty] = Field(max_length=5)


class ToolSelection(Contract):
    tool_needs: list[ProposedTool] = Field(max_length=4)


class Clarification(Contract):
    question: str
    answer: str | None


class SourceExcerpt(Contract):
    chunk_id: NonEmpty
    quote: NonEmpty


class VerifiedExcerpt(SourceExcerpt):
    source_path: str | None = None
    locator: str | None = None


class CoverageDecision(Contract):
    topic_number: int = Field(ge=1)
    supported: bool
    reason: NonEmpty
    evidence: list[SourceExcerpt] = Field(max_length=3)


class CoverageReview(Contract):
    topics: list[CoverageDecision]


class TopicAssessment(Contract):
    topic: str
    status: Literal["supported", "unsupported"]
    reason: str
    evidence: list[VerifiedExcerpt]


class Requirements(Contract):
    schema_version: Literal[1] = 1
    brief: str = ""
    scope: str
    audience: str
    tone: str
    must_answer_topics: list[str]
    must_refuse_topics: list[str]
    topics: list[TopicAssessment]
    clarifications: list[Clarification]
    assumptions: list[str]
    tools: list[ToolNeed] = Field(default_factory=list)
    sources: list[Source]
    skipped_inputs: list[SkippedInput]


class RetrievalSettings(Contract):
    chunk_words: int = Field(default=220, ge=80, le=400)
    overlap_words: int = Field(default=30, ge=0, le=60)
    top_k: int = Field(default=4, ge=2, le=8)


class AgentDraft(Contract):
    system_prompt: Annotated[NonEmpty, Field(max_length=3000)]
    retrieval: RetrievalSettings


ANSWER_CONTRACT = (
    "Return status answer, clarify, or refuse, with text and citations. "
    "Cite exact evidence IDs on answers. Ask one specific question to clarify. "
    "Explain an unsupported or out-of-scope request briefly. Cite a source that explicitly "
    "documents the policy limit. Use no citations when there is no relevant evidence."
)


class AgentDefinition(Contract):
    schema_version: Literal[1] = 1
    system_prompt: NonEmpty
    retrieval: RetrievalSettings = Field(default_factory=RetrievalSettings)
    tool_ids: list[ToolId] = Field(default_factory=list, max_length=4)
    output_contract: NonEmpty = ANSWER_CONTRACT
    docs_path: NonEmpty = "sources"
    sources: list[Source] = Field(default_factory=list)
    model_id: NonEmpty = "qwen3:4b-instruct-2507-q4_K_M"


class ChatResponse(Contract):
    status: Literal["answer", "clarify", "refuse"]
    text: NonEmpty
    # A composite response can cover four independently grounded parts.
    citations: list[NonEmpty] = Field(max_length=64)

    def for_output(self) -> Self:
        """Use the public response contract for unsupported or out-of-scope refusals."""
        if self.status == "refuse" and self.citations:
            return self.model_copy(update={"citations": []})
        return self
