import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pypdf import PageObject, PdfWriter
from pypdf.errors import PdfReadError
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from forgeai.contracts import Requirements, TopicAssessment
from forgeai.documents import load_corpus
from forgeai.readiness import DocumentReadiness, document_readiness


def write_pdf(path: Path, *, blank_pages: int = 0) -> None:
    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    page[NameObject("/Resources")] = DictionaryObject(
        {
            NameObject("/Font"): DictionaryObject(
                {
                    NameObject("/F1"): DictionaryObject(
                        {
                            NameObject("/Type"): NameObject("/Font"),
                            NameObject("/Subtype"): NameObject("/Type1"),
                            NameObject("/BaseFont"): NameObject("/Helvetica"),
                        }
                    )
                }
            )
        }
    )
    contents = DecodedStreamObject()
    contents.set_data(b"BT /F1 12 Tf 48 740 Td (Blue lantern storage) Tj ET")
    page.replace_contents(contents)
    for _ in range(blank_pages):
        writer.add_blank_page(width=612, height=792)
    writer.write(path)


class DocumentsTest(unittest.TestCase):
    def test_load_supported_documents_and_report_unusable_sources(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "nested").mkdir()
            (root / "nested" / "zeta.md").write_text("# Zeta\nKeep the key.", encoding="utf-8")
            (root / "alpha.TXT").write_text("Read the notice.", encoding="utf-8")
            (root / "empty.txt").write_text("  \n", encoding="utf-8")
            (root / "note.docx").write_bytes(b"unsupported")
            (root / "broken.md").write_bytes(b"\xff")
            (root / "corrupt.pdf").write_bytes(b"invalid PDF")
            (root / "unreadable.txt").write_text(
                "Readable only outside the test.", encoding="utf-8"
            )
            write_pdf(root / "guide.pdf")

            read_bytes = Path.read_bytes

            def simulate_unreadable(path: Path) -> bytes:
                if path.name == "unreadable.txt":
                    raise PermissionError("simulated read failure")
                return read_bytes(path)

            with patch.object(Path, "read_bytes", simulate_unreadable):
                corpus = load_corpus(root)

            self.assertEqual(
                [doc.path for doc in corpus.documents], ["alpha.TXT", "guide.pdf", "nested/zeta.md"]
            )
            self.assertEqual([doc.kind for doc in corpus.documents], ["txt", "pdf", "md"])
            self.assertEqual(
                [issue.path for issue in corpus.issues],
                ["broken.md", "corrupt.pdf", "empty.txt", "note.docx", "unreadable.txt"],
            )
            pdf_chunk = corpus.chunks[1]
            self.assertEqual(pdf_chunk.locator, "page 1, words 1-3")
            self.assertIn("Blue lantern storage", pdf_chunk.text)
            self.assertEqual(pdf_chunk.document_id, corpus.documents[1].id)

    def test_ids_are_stable_across_roots_and_content_edits(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first_root = root / "first"
            second_root = root / "second"
            first_root.mkdir()
            second_root.mkdir()
            original = b"one two  three\nfour five six seven eight"
            replacement = b"one two  three\nfour five six seven NINE"
            (first_root / "manual.md").write_bytes(original)
            (second_root / "manual.md").write_bytes(replacement)
            first = load_corpus(first_root, chunk_words=4, overlap_words=1)
            second = load_corpus(second_root, chunk_words=4, overlap_words=1)
            first_document = first.documents[0]
            second_document = second.documents[0]

            self.assertEqual(first_document.id, second_document.id)
            self.assertEqual(first_document.sha256, hashlib.sha256(original).hexdigest())
            self.assertEqual(second_document.sha256, hashlib.sha256(replacement).hexdigest())
            self.assertEqual(
                [chunk.id for chunk in first.chunks], [chunk.id for chunk in second.chunks]
            )
            self.assertEqual(
                [chunk.locator for chunk in first.chunks], ["words 1-4", "words 4-7", "words 7-8"]
            )
            self.assertEqual(first.chunks[0].text, "one two  three\nfour")
            self.assertEqual(first.chunks[-1].text, "seven eight")
            self.assertEqual(second.chunks[-1].text, "seven NINE")

    def test_csv_keeps_headers_row_values_and_locator(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "catalog.csv").write_text(
                'Item ID,Name,Price\r\nGC-011,"Gasket, rubber",12.00\r\n'
                'INVALID,Too few fields\r\nMB-004,"Motor\r\nbracket",4.50\r\n',
                encoding="utf-8-sig",
            )
            corpus = load_corpus(root)
            document = corpus.documents[0]
            rows = corpus.csv_rows[document.id]

            self.assertEqual(document.columns, ("Item ID", "Name", "Price"))
            self.assertEqual(
                rows[0].values, {"Item ID": "GC-011", "Name": "Gasket, rubber", "Price": "12.00"}
            )
            self.assertEqual(rows[1].values["Name"], "Motor\r\nbracket")
            self.assertEqual([chunk.locator for chunk in corpus.chunks], ["row 2", "row 4"])
            self.assertEqual([row.chunk_id for row in rows], [chunk.id for chunk in corpus.chunks])
            self.assertEqual(
                [issue.reason for issue in corpus.issues], ["row 3 has 2 values for 3 columns"]
            )
            self.assertEqual(corpus.search("How much is GC-011?", top_k=1)[0].id, rows[0].chunk_id)

    def test_search_uses_literal_terms_and_can_return_no_match(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "leave.txt").write_text(
                "Annual leave request takes two weeks.", encoding="utf-8"
            )
            (root / "expenses.txt").write_text(
                "Equipment expenses require a receipt.", encoding="utf-8"
            )
            corpus = load_corpus(root)

            match = corpus.search('What is the "ANNUAL LEAVE" (request*)?', top_k=1)
            self.assertEqual(len(match), 1)
            self.assertIn("Annual leave", match[0].text)
            self.assertEqual(corpus.search("What is the muniment?"), [])
            self.assertEqual(corpus.search("() **"), [])
            self.assertEqual(corpus.search("leave", top_k=0), [])

    def test_ignores_nested_file_and_directory_symlinks(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            outer = Path(directory)
            root = outer / "corpus"
            root.mkdir()
            (root / "nested").mkdir()
            (root / "valid.md").write_text("Inside the supplied corpus.", encoding="utf-8")
            (outer / "private").mkdir()
            (outer / "private" / "other.txt").write_text("External text.", encoding="utf-8")
            (root / "nested" / "file.md").symlink_to(outer / "private" / "other.txt")
            (root / "nested" / "folder").symlink_to(outer / "private", target_is_directory=True)
            (root / "alias.md").symlink_to(root / "valid.md")
            corpus = load_corpus(root)

            self.assertEqual([document.path for document in corpus.documents], ["valid.md"])
            self.assertEqual(
                [issue.path for issue in corpus.issues],
                ["alias.md", "nested/file.md", "nested/folder"],
            )
            self.assertEqual(corpus.search("external"), [])


if __name__ == "__main__":
    unittest.main()


def test_exact_excerpt_does_not_match_part_of_a_number():
    from forgeai.documents import find_exact_excerpt

    assert find_exact_excerpt("The deadline is 14 days.", "4 days") is None
    assert find_exact_excerpt("The deadline is 14\n days.", "14 days") == "14\n days"


def test_document_preflight_flags_duplicates_pdf_pages_and_skipped_inputs(tmp_path):
    write_pdf(tmp_path / "manual.pdf", blank_pages=2)
    blank = PdfWriter()
    blank.add_blank_page(width=612, height=792)
    blank.write(tmp_path / "blank.pdf")
    (tmp_path / "a.md").write_text("An authoritative document.", encoding="utf-8")
    (tmp_path / "copy.txt").write_bytes((tmp_path / "a.md").read_bytes())
    (tmp_path / "ignored.docx").write_bytes(b"An authoritative document.")

    corpus = load_corpus(tmp_path)
    report = document_readiness(corpus)
    assert not report.coverage_reviewed
    assert not report.topic_gaps
    assert report.usable_files == 3
    assert set(report.indexed_paths) == {"a.md", "copy.txt", "manual.pdf"}
    assert len({doc.id for doc in corpus.documents}) == 3
    assert [(item.path, item.matches) for item in report.duplicate_files] == [("copy.txt", "a.md")]
    assert [(item.path, item.page, item.code) for item in report.pdf_page_issues] == [
        ("blank.pdf", 1, "no_extractable_text"),
        ("manual.pdf", 2, "no_extractable_text"),
        ("manual.pdf", 3, "no_extractable_text"),
    ]
    assert all("searchable copy" in item.action for item in report.pdf_page_issues)
    assert [item.path for item in report.skipped_inputs] == ["blank.pdf", "ignored.docx"]
    assert "Blue lantern storage" in corpus.search("lantern")[0].text
    assert DocumentReadiness.model_validate_json(report.model_dump_json()) == report


def test_document_preflight_distinguishes_page_failure_from_missing_text(tmp_path):
    write_pdf(tmp_path / "manual.pdf", blank_pages=1)
    with patch.object(
        PageObject, "extract_text", side_effect=["usable", PdfReadError("bad stream")]
    ):
        corpus = load_corpus(tmp_path)

    report = document_readiness(corpus)
    assert report.usable_files == 1
    assert report.skipped_inputs == []
    finding = report.pdf_page_issues[0]
    assert (finding.path, finding.page, finding.code) == ("manual.pdf", 2, "extraction_failed")
    assert "bad stream" in finding.reason
    # Existing intake still receives the original issue record.
    assert corpus.issues[0].reason == finding.reason


def test_readiness_requests_specific_evidence_for_unsupported_topics(tmp_path):
    (tmp_path / "membership.md").write_text("Cards are available at the desk.", encoding="utf-8")
    topics = [
        TopicAssessment(topic=topic, status=status, reason=reason, evidence=[])
        for topic, status, reason in [
            ("How to get a card", "supported", "The membership procedure is available."),
            ("Branch opening hours", "unsupported", "No schedule is available."),
            ("Replacement charges", "unsupported", "The replacement fee is not stated."),
        ]
    ]
    requirements = Requirements(
        scope="Library",
        audience="Readers",
        tone="Brief",
        must_answer_topics=[topic.topic for topic in topics],
        must_refuse_topics=["Personal account changes"],
        topics=topics,
        clarifications=[],
        assumptions=[],
        tools=[],
        sources=[],
        skipped_inputs=[],
    )
    report = document_readiness(load_corpus(tmp_path), requirements)
    assert report.coverage_reviewed
    assert [gap.topic for gap in report.topic_gaps] == [
        "Branch opening hours",
        "Replacement charges",
    ]
    hours, charges = report.topic_gaps
    assert hours.reason == "No schedule is available."
    assert "branch opening-hours schedule" in hours.evidence_requested
    assert "opening and closing times" in hours.evidence_requested
    assert "rate card or fee policy" in charges.evidence_requested
