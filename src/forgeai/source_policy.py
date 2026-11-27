"""Validate the optional requester-supplied authority for a set of catalogue files."""

from __future__ import annotations

import json
import re
from datetime import date
from pathlib import PurePosixPath
from typing import Annotated, Literal, Self

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    ValidationError,
    model_validator,
)

SOURCE_POLICY_FILENAME = "forgeai-sources.json"
CATALOGUE_FIELDS = frozenset({"part_number", "description", "unit", "currency", "unit_price"})
_ISO_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def _date(value: object) -> date:
    if type(value) is date:
        return value
    if not isinstance(value, str) or not _ISO_DATE.fullmatch(value):
        raise ValueError("use a date in YYYY-MM-DD format")
    return date.fromisoformat(value)


def _relative_path(value: object) -> str:
    if not isinstance(value, str) or not value or not value.isprintable() or "\\" in value:
        raise ValueError("use a plain relative POSIX path")
    path = PurePosixPath(value)
    if path.is_absolute() or any(part in ("", ".", "..") for part in value.split("/")):
        raise ValueError("use a plain relative POSIX path")
    return value


def _label(value: object) -> str:
    if not isinstance(value, str) or not value.isprintable():
        raise ValueError("use a printable name")
    return " ".join(value.split())


_Date = Annotated[date, BeforeValidator(_date)]
_RelativePath = Annotated[str, BeforeValidator(_relative_path), Field(max_length=512)]
_Label = Annotated[str, BeforeValidator(_label), Field(min_length=1, max_length=120)]


class CatalogueAuthority(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    path: _RelativePath
    supplier: _Label
    revision: _Label
    status: Literal["approved", "superseded"]
    effective_from: _Date
    effective_to: _Date | None = None
    vessels: tuple[_Label, ...] = Field(default=(), max_length=100)

    @model_validator(mode="after")
    def validate_scope(self) -> Self:
        if self.effective_to is not None and self.effective_to < self.effective_from:
            raise ValueError("effective_to must be on or after effective_from")
        if len({vessel.casefold() for vessel in self.vessels}) != len(self.vessels):
            raise ValueError("vessels must contain distinct names")
        return self

    def applies_on(self, day: date) -> bool:
        return (
            self.status == "approved"
            and self.effective_from <= day
            and (self.effective_to is None or day <= self.effective_to)
        )


class SourcePolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal[1]
    as_of: _Date
    purchasing_policy: _RelativePath
    catalogues: tuple[CatalogueAuthority, ...] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def validate_catalogues(self) -> Self:
        if len({entry.path.casefold() for entry in self.catalogues}) != len(self.catalogues):
            raise ValueError("each catalogue path must be declared exactly once")
        return self


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def parse_source_policy(data: bytes) -> SourcePolicy:
    try:
        value = json.loads(data.decode("utf-8"), object_pairs_hook=_unique_object)
    except (ValueError, RecursionError) as error:
        raise ValueError(
            f"{SOURCE_POLICY_FILENAME} must contain valid UTF-8 JSON with unique keys."
        ) from error
    if not isinstance(value, dict) or type(value.get("schema_version")) is not int:
        raise ValueError(f"{SOURCE_POLICY_FILENAME} requires integer schema_version 1.")
    try:
        return SourcePolicy.model_validate(value)
    except ValidationError as error:
        issue = error.errors(include_input=False)[0]
        location = ".".join(map(str, issue["loc"]))
        detail = f"{location}: {issue['msg']}" if location else issue["msg"]
        raise ValueError(f"Invalid {SOURCE_POLICY_FILENAME}: {detail}.") from error
