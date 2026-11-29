"""Requester-facing findings from document inspection and coverage review."""

from __future__ import annotations

import re
from typing import Literal

from pydantic import Field

from forgeai.contracts import Contract, Requirements
from forgeai.documents import Corpus, DuplicateFile


class PdfPageFinding(Contract):
    path: str
    page: int = Field(ge=1)
    code: Literal["no_extractable_text", "extraction_failed"]
    reason: str
    action: str


class SkippedInputFinding(Contract):
    path: str
    reason: str
    action: str


class TopicGap(Contract):
    topic: str
    reason: str
    evidence_requested: str


class DocumentReadiness(Contract):
    schema_version: Literal[1] = 1
    coverage_reviewed: bool
    usable_files: int = Field(ge=0)
    indexed_paths: list[str] = Field(default_factory=list)
    duplicate_files: list[DuplicateFile]
    pdf_page_issues: list[PdfPageFinding]
    skipped_inputs: list[SkippedInputFinding]
    topic_gaps: list[TopicGap]


_PDF_PAGE_ACTIONS = {
    "no_extractable_text": (
        "If this page contains information, upload a searchable copy or provide the page text."
    ),
    "extraction_failed": "Re-export the PDF as a searchable file or provide the page text.",
}
_INPUT_ACTIONS = {
    "unsupported file type": "Supply this material as a PDF, UTF-8 text or Markdown, or CSV.",
    "file is not valid UTF-8": "Re-export the file using UTF-8 encoding.",
    "symbolic link skipped": "Upload the original file directly.",
    "not a regular file": "Upload a regular file with the relevant information.",
    "empty document": "Upload a copy that contains the relevant text.",
    "no nonempty data rows": "Supply a CSV with headers and at least one complete data row.",
    "no extractable text (scanned PDFs require OCR)": (
        "Upload a searchable PDF, use OCR on the scanned pages, or supply the text separately."
    ),
}
_HOURS = re.compile(
    r"\b(?:(?:opening|business|operating|office|service|branch|holiday|visiting) hours|"
    r"hours of operation|(?:opening|closing) times?|"
    r"(?:when|what time)\b[^.!?]{0,65}\b(?:opens?|closes?))\b",
    re.IGNORECASE,
)
_EVIDENCE_TYPES = (
    (
        re.compile(
            r"\b(?:fees?|charges?|pricing|prices?|rates?|costs?|deposits?|refunds?)\b", re.I
        ),
        "the current rate card or fee policy",
        "the amounts, billing units, and when each charge or refund applies",
    ),
    (
        re.compile(r"\b(?:eligib\w+|qualif\w+|who (?:can|may)|requirements?)\b", re.I),
        "the current eligibility rules",
        "who qualifies, any limits, and any exceptions",
    ),
    (
        re.compile(r"\b(?:time limits?|deadlines?|duration|periods?|how long|how soon)\b", re.I),
        "the current rule or timetable",
        "the time limit, when it starts, and any exceptions",
    ),
    (
        re.compile(r"\b(?:how to|how do|procedures?|process|steps?)\b", re.I),
        "the current procedure",
        "the required steps, who handles them, and any conditions",
    ),
)


def _input_action(reason: str) -> str:
    if reason in _INPUT_ACTIONS:
        return _INPUT_ACTIONS[reason]
    if reason.startswith("row "):
        return "Correct or replace this row so its values match the CSV headers."
    if reason == "could not parse pdf: encrypted PDF":
        return "Supply an authorized, unlocked copy of the PDF."
    if reason.startswith("could not parse "):
        return "Re-export the file in its supported format and upload the corrected copy."
    return "Upload a readable copy of the relevant material."


def _evidence_request(topic: str) -> str:
    if _HOURS.search(topic):
        if re.search(r"\bbranch(?:es)?\b", topic, re.IGNORECASE):
            return (
                "Supply the current branch opening-hours schedule showing each branch’s open days, "
                "opening and closing times, and any holiday exceptions."
            )
        return (
            f"Supply the current schedule for “{topic}”, including open days, opening and closing "
            "times, and any exceptions."
        )
    for pattern, source, details in _EVIDENCE_TYPES:
        if pattern.search(topic):
            return f"Supply {source} for “{topic}”, including {details}."
    return (
        f"Supply a current authoritative source that directly answers “{topic}” and states the "
        "applicable facts, conditions, and exceptions."
    )


def document_readiness(
    corpus: Corpus, requirements: Requirements | None = None
) -> DocumentReadiness:
    """Report file checks, optionally enriched with a completed coverage assessment."""
    page_failures = {(issue.path, issue.reason) for issue in corpus.pdf_page_issues}
    topics = requirements.topics if requirements else []
    indexed_paths = [doc.path for doc in corpus.documents if doc.kind != "source_policy"]
    return DocumentReadiness(
        coverage_reviewed=bool(topics),
        usable_files=len(indexed_paths),
        indexed_paths=indexed_paths,
        duplicate_files=corpus.duplicate_files,
        pdf_page_issues=[
            PdfPageFinding(
                path=issue.path,
                page=issue.page,
                code=issue.code,
                reason=issue.reason,
                action=_PDF_PAGE_ACTIONS[issue.code],
            )
            for issue in corpus.pdf_page_issues
        ],
        skipped_inputs=[
            SkippedInputFinding(
                path=issue.path,
                reason=issue.reason,
                action=_input_action(issue.reason),
            )
            for issue in corpus.issues
            if (issue.path, issue.reason) not in page_failures
        ],
        topic_gaps=[
            TopicGap(
                topic=topic.topic,
                reason=topic.reason,
                evidence_requested=_evidence_request(topic.topic),
            )
            for topic in topics
            if topic.status == "unsupported"
        ],
    )
