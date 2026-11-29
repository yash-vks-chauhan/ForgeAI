"""Sign a browser-held agent snapshot and recover its original run artifacts."""

from __future__ import annotations

import hmac
import os
import secrets
import shutil
from hashlib import sha256
from pathlib import Path, PurePosixPath
from tempfile import NamedTemporaryFile
from typing import Annotated
from zipfile import BadZipFile, ZipFile

from pydantic import Field

from forgeai.contracts import AgentDefinition, Contract
from forgeai.suggested_questions import SuggestedQuestion

MAX_ARCHIVE_BYTES = 40 * 1024 * 1024
MAX_ARCHIVE_FILES = 4_096
MAX_SNAPSHOT_BYTES = MAX_ARCHIVE_BYTES + 2 * 1024 * 1024
_MAX_METADATA_BYTES = 256 * 1024
_HEADER = b"FORGEAI-AGENT\x01"
_SIGNATURE_BYTES = sha256().digest_size


class SnapshotMetadata(Contract):
    id: str = Field(pattern=r"\A[A-Za-z0-9_-]{32}\z")
    elapsed_seconds: int | None = Field(default=None, ge=0)
    run_status: str | None = None
    stop_reason: str | None = None
    events: list[Annotated[str, Field(max_length=500)]] = Field(default_factory=list, max_length=60)
    additional_suggestions: list[SuggestedQuestion] = Field(default_factory=list, max_length=24)
    suggestion_refills: int = Field(default=0, ge=0, le=4)


def signing_key(secret: str) -> bytes:
    """Derive a purpose-specific signing key from a server-only, stable credential."""
    if secret:
        material = secret.encode("utf-8")
    else:
        local_state = os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state"
        path = Path(
            os.environ.get("FORGEAI_SNAPSHOT_KEY_FILE")
            or Path(local_state) / "forgeai" / "snapshot-key"
        ).expanduser()
        if not path.is_file():
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with NamedTemporaryFile(dir=path.parent, prefix=".snapshot-key-", delete=False) as file:
                pending = Path(file.name)
                try:
                    file.write(secrets.token_bytes(32))
                    file.flush()
                    os.fsync(file.fileno())
                    file.close()
                    try:
                        path.hardlink_to(pending)
                    except FileExistsError:
                        pass
                finally:
                    pending.unlink(missing_ok=True)
        material = path.read_bytes()
        if len(material) != 32:
            raise OSError("The local ForgeAI signing key is invalid.")
    return hmac.digest(material, b"ForgeAI browser snapshot signing v1", "sha256")


def make_snapshot(metadata: SnapshotMetadata, archive: bytes, key: bytes) -> bytes:
    encoded = metadata.model_dump_json().encode("utf-8")
    payload = _HEADER + len(encoded).to_bytes(4, "big") + encoded + archive
    if len(encoded) > _MAX_METADATA_BYTES or len(payload) + _SIGNATURE_BYTES > MAX_SNAPSHOT_BYTES:
        raise ValueError("This run is too large to save in this browser.")
    return payload + hmac.digest(key, payload, "sha256")


def read_snapshot(data: bytes | bytearray, key: bytes) -> tuple[SnapshotMetadata, memoryview]:
    view = memoryview(data)
    signed = view[:-_SIGNATURE_BYTES]
    metadata_start = len(_HEADER) + 4
    if (
        len(data) > MAX_SNAPSHOT_BYTES
        or len(signed) <= metadata_start
        or signed[: len(_HEADER)] != _HEADER
        or not hmac.compare_digest(hmac.digest(key, signed, "sha256"), view[-_SIGNATURE_BYTES:])
    ):
        raise ValueError("This saved agent cannot be verified by this ForgeAI deployment.")
    metadata_size = int.from_bytes(signed[len(_HEADER) : metadata_start], "big")
    metadata_end = metadata_start + metadata_size
    if not 0 < metadata_size <= _MAX_METADATA_BYTES or metadata_end >= len(signed):
        raise ValueError("The saved agent metadata is invalid.")
    return SnapshotMetadata.model_validate_json(bytes(signed[metadata_start:metadata_end])), signed[
        metadata_end:
    ]


def unpack_snapshot(archive_path: Path, output: Path) -> None:
    """Extract after signature verification, writing regular files into a private staging run."""
    output.mkdir()
    try:
        with ZipFile(archive_path) as archive:
            entries = archive.infolist()
            if (
                len(entries) > MAX_ARCHIVE_FILES
                or sum(item.file_size for item in entries) > MAX_ARCHIVE_BYTES
            ):
                raise ValueError("The saved agent exceeds the artifact limits.")
            seen = set()
            for item in entries:
                path = PurePosixPath(item.filename)
                if (
                    not path.parts
                    or path.is_absolute()
                    or path.as_posix() != item.orig_filename
                    or any(
                        part in (".", "..") or "\\" in part or Path(part).name != part
                        for part in path.parts
                    )
                    or path in seen
                ):
                    raise ValueError("The saved agent contains an invalid artifact path.")
                seen.add(path)
                destination = output.joinpath(*path.parts)
                destination.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(item) as source, destination.open("xb") as target:
                    shutil.copyfileobj(source, target)
    except (BadZipFile, FileExistsError, IsADirectoryError, NotADirectoryError) as error:
        raise ValueError("The saved agent archive is invalid.") from error

    try:
        definition = AgentDefinition.model_validate_json((output / "agent.json").read_bytes())
    except FileNotFoundError as error:
        raise ValueError("The saved run has no generated agent.") from error
    docs = (output / definition.docs_path).resolve()
    if not docs.is_relative_to(output.resolve()) or not docs.is_dir():
        raise ValueError("The saved agent sources are missing or invalid.")
