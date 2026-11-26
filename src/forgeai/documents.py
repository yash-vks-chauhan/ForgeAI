"""Load supplied documents and retrieve verifiable excerpts."""

from __future__ import annotations

import csv
import hashlib
import io
import os
import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from pypdf import PdfReader
from pypdf.errors import PyPdfError

SUPPORTED_KINDS = {".pdf": "pdf", ".txt": "txt", ".md": "md", ".csv": "csv"}
QUERY_STOP_WORDS = frozenset(
    "a an and are as at be been but by can could do does for from had has have how "
    "i if in is it of on or should that the their them these they this to was what "
    "when where which who will with would you your".split()
)


def find_exact_excerpt(text: str, quote: str) -> str | None:
    """Return the source's verbatim passage, allowing whitespace differences."""
    terms = quote.split()
    if not terms:
        return None
    pattern = r"\s+".join(map(re.escape, terms))
    if re.match(r"\w", terms[0]):
        pattern = r"(?<!\w)" + pattern
    if re.search(r"\w$", terms[-1]):
        pattern += r"(?!\w)"
    match = re.search(pattern, text)
    return match[0] if match is not None else None


@dataclass(frozen=True)
class Document:
    id: str
    path: str
    sha256: str
    kind: str
    columns: tuple[str, ...] = ()


@dataclass(frozen=True)
class Chunk:
    id: str
    document_id: str
    locator: str
    text: str


@dataclass(frozen=True)
class InputIssue:
    path: str
    reason: str


@dataclass(frozen=True)
class CsvRow:
    chunk_id: str
    values: dict[str, str]


@dataclass
class Corpus:
    documents: list[Document]
    chunks: list[Chunk]
    issues: list[InputIssue]
    csv_rows: dict[str, list[CsvRow]]

    def search(self, query: str, top_k: int = 4) -> list[Chunk]:
        """Return BM25-ranked chunks for the query's literal terms."""
        if top_k < 0:
            raise ValueError("top_k must be nonnegative")
        query_terms = re.findall(r"[^\W_]+", query.casefold())
        terms = list(dict.fromkeys(term for term in query_terms if term not in QUERY_STOP_WORDS))
        if not terms or not self.chunks or not top_k:
            return []

        # Bind the expression in SQL and quote each literal for the FTS parser.
        match = " OR ".join(f'"{term}"' for term in terms[:64])
        paths = {document.id: document.path for document in self.documents}
        with closing(sqlite3.connect(":memory:")) as connection:
            try:
                connection.execute("CREATE VIRTUAL TABLE excerpts USING fts5(text, source_path)")
            except sqlite3.OperationalError as error:
                raise RuntimeError("Lexical retrieval requires SQLite with FTS5 enabled") from error
            connection.executemany(
                "INSERT INTO excerpts (rowid, text, source_path) VALUES (?, ?, ?)",
                (
                    (index, chunk.text, paths[chunk.document_id])
                    for index, chunk in enumerate(self.chunks, start=1)
                ),
            )
            matches = connection.execute(
                """
                SELECT rowid FROM excerpts
                WHERE excerpts MATCH ?
                ORDER BY bm25(excerpts, 1.0, 0.35), rowid
                LIMIT ?
                """,
                (match, top_k),
            )
            return [self.chunks[rowid - 1] for (rowid,) in matches]


def load_corpus(root: Path, chunk_words: int = 220, overlap_words: int = 30) -> Corpus:
    """Read supported regular files beneath root without following symbolic links."""
    if chunk_words < 1 or not 0 <= overlap_words < chunk_words:
        raise ValueError("chunk_words must be positive and overlap_words must be smaller")
    root = Path(root).resolve(strict=True)
    if not root.is_dir():
        raise NotADirectoryError(root)

    corpus = Corpus(documents=[], chunks=[], issues=[], csv_rows={})
    for source in _discover_sources(root, corpus.issues):
        path = source.relative_to(root).as_posix()
        kind = SUPPORTED_KINDS.get(source.suffix.lower())
        if kind is None:
            corpus.issues.append(InputIssue(path, "unsupported file type"))
            continue

        try:
            data = source.read_bytes()
        except OSError as error:
            corpus.issues.append(
                InputIssue(path, f"could not read file: {error.strerror or error}")
            )
            continue

        path_hash = hashlib.sha256(path.encode("utf-8", errors="surrogateescape")).hexdigest()
        document_id = f"d-{path_hash[:16]}"
        content_hash = hashlib.sha256(data).hexdigest()
        columns: tuple[str, ...] = ()
        rows: list[CsvRow] = []
        try:
            if kind == "pdf":
                chunks = _pdf_chunks(
                    data, document_id, path, chunk_words, overlap_words, corpus.issues
                )
            elif kind == "csv":
                columns, rows, chunks = _csv_chunks(data, document_id, path, corpus.issues)
            else:
                text = data.decode("utf-8-sig")
                chunks = _text_chunks(text, document_id, "text", "", chunk_words, overlap_words)
        except UnicodeDecodeError:
            corpus.issues.append(InputIssue(path, "file is not valid UTF-8"))
            continue
        except (csv.Error, KeyError, OSError, PyPdfError, ValueError) as error:
            corpus.issues.append(InputIssue(path, f"could not parse {kind}: {error}"))
            continue

        if not chunks:
            reason = {
                "csv": "no nonempty data rows",
                "pdf": "no extractable text (scanned PDFs require OCR)",
            }.get(kind, "empty document")
            corpus.issues.append(InputIssue(path, reason))
            continue
        corpus.documents.append(Document(document_id, path, content_hash, kind, columns))
        corpus.chunks.extend(chunks)
        if kind == "csv":
            corpus.csv_rows[document_id] = rows

    corpus.issues.sort(key=lambda issue: (issue.path, issue.reason))
    return corpus


def _discover_sources(root: Path, issues: list[InputIssue]) -> list[Path]:
    sources: list[Path] = []

    def record_walk_error(error: OSError) -> None:
        path = Path(error.filename).relative_to(root).as_posix() if error.filename else "."
        issues.append(InputIssue(path, f"could not list directory: {error.strerror or error}"))

    for directory, subdirectories, filenames in os.walk(root, onerror=record_walk_error):
        parent = Path(directory)
        retained_directories = []
        for name in subdirectories:
            path = parent / name
            if path.is_symlink():
                issues.append(
                    InputIssue(path.relative_to(root).as_posix(), "symbolic link skipped")
                )
            else:
                retained_directories.append(name)
        subdirectories[:] = retained_directories

        for name in filenames:
            path = parent / name
            if path.is_symlink():
                issues.append(
                    InputIssue(path.relative_to(root).as_posix(), "symbolic link skipped")
                )
            elif not path.is_file():
                issues.append(InputIssue(path.relative_to(root).as_posix(), "not a regular file"))
            else:
                sources.append(path)
    return sorted(sources, key=lambda path: path.relative_to(root).as_posix())


def _text_chunks(
    text: str,
    document_id: str,
    section_id: str,
    locator_prefix: str,
    chunk_words: int,
    overlap_words: int,
) -> list[Chunk]:
    words = list(re.finditer(r"\S+", text))
    chunks = []
    for start in range(0, len(words), chunk_words - overlap_words):
        end = min(start + chunk_words, len(words))
        locator = f"{locator_prefix}words {start + 1}-{end}"
        excerpt = text[words[start].start() : words[end - 1].end()]
        chunks.append(
            Chunk(f"{document_id}:{section_id}:{start + 1}", document_id, locator, excerpt)
        )
        if end == len(words):
            break
    return chunks


def _pdf_chunks(
    data: bytes,
    document_id: str,
    path: str,
    chunk_words: int,
    overlap_words: int,
    issues: list[InputIssue],
) -> list[Chunk]:
    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted:
        raise ValueError("encrypted PDF")
    chunks = []
    for page_number, page in enumerate(reader.pages, start=1):
        try:
            text = page.extract_text() or ""
        except (KeyError, OSError, PyPdfError, ValueError) as error:
            issues.append(InputIssue(path, f"could not extract page {page_number}: {error}"))
            continue
        chunks.extend(
            _text_chunks(
                text,
                document_id,
                f"p{page_number}",
                f"page {page_number}, ",
                chunk_words,
                overlap_words,
            )
        )
    return chunks


def _csv_chunks(
    data: bytes, document_id: str, path: str, issues: list[InputIssue]
) -> tuple[tuple[str, ...], list[CsvRow], list[Chunk]]:
    reader = csv.reader(io.StringIO(data.decode("utf-8-sig"), newline=""), strict=True)
    columns = tuple(next(reader, ()))
    if any(not column.strip() for column in columns) or len(set(columns)) != len(columns):
        raise ValueError("CSV header contains blank or duplicate column names")

    rows = []
    chunks = []
    for row_number, fields in enumerate(reader, start=2):
        if not any(field.strip() for field in fields):
            continue
        if len(fields) != len(columns):
            issues.append(
                InputIssue(
                    path, f"row {row_number} has {len(fields)} values for {len(columns)} columns"
                )
            )
            continue

        values = dict(zip(columns, fields, strict=True))
        chunk_id = f"{document_id}:r{row_number}"
        excerpt = "\n".join(f"{name}: {value}" for name, value in values.items())
        rows.append(CsvRow(chunk_id, values))
        chunks.append(Chunk(chunk_id, document_id, f"row {row_number}", excerpt))
    return columns, rows, chunks
