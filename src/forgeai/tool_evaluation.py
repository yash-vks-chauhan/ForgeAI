"""Deterministic checks on the tool records produced by an evaluated answer."""

from __future__ import annotations

import ast
from collections.abc import Sequence
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING, Literal, Self

from pydantic import Field, field_validator, model_validator

from forgeai.contracts import Contract, NonEmpty, ToolId
from forgeai.tools import (
    BINARY_OPERATORS,
    CALCULATION_LABEL,
    DECIMAL_LITERAL,
    MAX_EXPRESSION_LENGTH,
    ToolResult,
    calculation_label_key,
)

if TYPE_CHECKING:
    from forgeai.documents import Corpus

ToolCheckKind = Literal[
    "csv_lookup_call",
    "csv_lookup_row",
    "csv_lookup_arguments",
    "calculator_call",
    "calculator_entries",
    "calculator_arguments",
    "calculator_result",
    "tool_order",
    "forbidden_tool",
    "rejected_call",
]


def _operand(node: ast.expr, expression: str) -> tuple:
    if isinstance(node, ast.Constant):
        raw = ast.get_source_segment(expression, node)
        if raw is not None and DECIMAL_LITERAL.fullmatch(raw):
            return "number", Decimal(raw)
    if isinstance(node, ast.UnaryOp):
        operand = _operand(node.operand, expression)
        if isinstance(node.op, ast.UAdd):
            return operand
        if isinstance(node.op, ast.USub):
            return (
                ("number", operand[1].copy_negate())
                if operand[0] == "number"
                else ("negative", operand)
            )
    if isinstance(node, ast.BinOp) and type(node.op) in BINARY_OPERATORS:
        operator = type(node.op).__name__
        operands = [_operand(node.left, expression), _operand(node.right, expression)]
        if isinstance(node.op, (ast.Add, ast.Mult)):
            # Parentheses and ordering may change without changing the sourced operands.
            terms = [
                term for part in operands for term in (part[1] if part[0] == operator else [part])
            ]
            operands = sorted(terms)
        return operator, tuple(operands)
    raise ValueError("Expected calculator operators and decimal literals.")


def _expression_key(expression: object) -> tuple | None:
    if not isinstance(expression, str) or len(expression) > MAX_EXPRESSION_LENGTH:
        return None
    try:
        expression = expression.strip()
        return _operand(ast.parse(expression, mode="eval").body, expression)
    except (ValueError, SyntaxError):
        return None


class CsvLookupExpectation(Contract):
    """Expected fields and permitted identifiers for a single source row."""

    document_id: NonEmpty
    chunk_id: NonEmpty
    values: dict[str, str] = Field(min_length=1)
    keys: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def valid_lookup_keys(self) -> Self:
        if (
            any(not key.strip() for key in self.keys)
            or len(set(self.keys)) != len(self.keys)
            or not set(self.keys) <= self.values.keys()
        ):
            raise ValueError("Lookup keys must name distinct fields supplied in the expected row.")
        return self


class CalculationExpectation(Contract):
    label: NonEmpty | None = None
    expression: NonEmpty
    value: Decimal = Field(allow_inf_nan=False)

    @field_validator("expression")
    @classmethod
    def valid_expression(cls, expression: str) -> str:
        if _expression_key(expression) is None:
            raise ValueError("Expected a valid calculator expression.")
        return expression

    @field_validator("label")
    @classmethod
    def valid_label(cls, label: str | None) -> str | None:
        if label is not None and not CALCULATION_LABEL.fullmatch(label):
            raise ValueError("Expected a valid calculator label.")
        return label


class ToolExpectation(Contract):
    schema_version: Literal[1] = 1
    csv_lookup: CsvLookupExpectation | None = None
    calculations: list[CalculationExpectation] = Field(default_factory=list)
    forbidden_tools: list[ToolId] = Field(default_factory=list)

    @model_validator(mode="after")
    def consistent_expectations(self) -> Self:
        if self.csv_lookup is None and not self.calculations and not self.forbidden_tools:
            raise ValueError("Declare at least one expected tool behavior.")
        if len(set(self.forbidden_tools)) != len(self.forbidden_tools):
            raise ValueError("Declare each forbidden tool once.")
        if (self.csv_lookup is not None and "csv_lookup" in self.forbidden_tools) or (
            self.calculations and "calculator" in self.forbidden_tools
        ):
            raise ValueError("A tool cannot be both required and forbidden.")
        labels = [
            calculation_label_key(item.label) if item.label is not None else None
            for item in self.calculations
        ]
        if len(labels) > 1 and (None in labels or len(set(labels)) != len(labels)):
            raise ValueError("Give each of multiple expected calculations a distinct label.")
        return self


class ToolCheck(Contract):
    kind: ToolCheckKind
    passed: bool
    detail: NonEmpty


class ToolBehaviorResult(Contract):
    outcome: Literal["pass", "fail", "unscored"]
    checks: list[ToolCheck] = Field(default_factory=list)


def resolve_tool_expectation(expectation: ToolExpectation, corpus: Corpus) -> ToolExpectation:
    """Rebind a moved CSV row only if its complete contents uniquely match the frozen row."""
    lookup = expectation.csv_lookup
    if lookup is None:
        return expectation
    rows = corpus.csv_rows.get(lookup.document_id, []) + corpus.governed_rows.get(
        lookup.document_id, []
    )
    matching = [row.chunk_id for row in rows if row.values == lookup.values]
    if len(matching) != 1 or matching[0] == lookup.chunk_id:
        return expectation
    return expectation.model_copy(
        update={"csv_lookup": lookup.model_copy(update={"chunk_id": matching[0]})}
    )


def _csv_checks(expectation: CsvLookupExpectation, lookups: list[ToolResult]) -> list[ToolCheck]:
    checks = [
        ToolCheck(
            kind="csv_lookup_call",
            passed=len(lookups) == 1,
            detail=f"Expected one CSV lookup and observed {len(lookups)}.",
        )
    ]
    if len(lookups) != 1:
        return checks

    lookup = lookups[0]
    data = lookup.data
    matches = data.get("matches")
    right_row = (
        data.get("document_id") == expectation.document_id
        and type(data.get("match_count")) is int
        and data["match_count"] == 1
        and lookup.citations == (expectation.chunk_id,)
        and isinstance(matches, list)
        and len(matches) == 1
        and isinstance(matches[0], dict)
        and all(matches[0].get(column) == value for column, value in expectation.values.items())
    )
    column, value = data.get("column"), data.get("value")
    valid_keys = expectation.keys or list(expectation.values)
    right_arguments = (
        data.get("document_id") == expectation.document_id
        and isinstance(column, str)
        and column in valid_keys
        and isinstance(value, str)
        and value.strip().casefold() == expectation.values[column].strip().casefold()
    )
    checks.extend(
        (
            ToolCheck(
                kind="csv_lookup_row",
                passed=right_row,
                detail=f"The lookup must return only the source row {expectation.chunk_id}.",
            ),
            ToolCheck(
                kind="csv_lookup_arguments",
                passed=right_arguments,
                detail="The lookup must use the expected source and a matching row identifier.",
            ),
        )
    )
    return checks


def _calculation_entries(calculators: list[ToolResult]) -> list[dict[str, object]]:
    entries = []
    for calculation in calculators:
        data = calculation.data
        if "results" not in data:
            entries.append(data)
        elif isinstance(bundle := data["results"], list) and bundle:
            entries.extend(item if isinstance(item, dict) else {} for item in bundle)
        else:
            entries.append({})
    return entries


def _result_value(value: object) -> Decimal | None:
    if not isinstance(value, str):
        return None
    try:
        number = Decimal(value)
        return number if number.is_finite() else None
    except InvalidOperation:
        return None


def _calculator_checks(
    expectations: list[CalculationExpectation], calculators: list[ToolResult]
) -> list[ToolCheck]:
    checks = [
        ToolCheck(
            kind="calculator_call",
            passed=bool(calculators),
            detail="The request requires a calculator call.",
        )
    ]
    if not calculators:
        return checks

    entries = _calculation_entries(calculators)
    by_label: dict[str, list[dict[str, object]]] = {}
    for entry in entries:
        if isinstance(label := entry.get("label"), str):
            by_label.setdefault(calculation_label_key(label), []).append(entry)
    checks.append(
        ToolCheck(
            kind="calculator_entries",
            passed=len(entries) == len(expectations),
            detail=f"Expected {len(expectations)} calculations and observed {len(entries)}.",
        )
    )
    for expectation in expectations:
        label = expectation.label
        matching = entries if label is None else by_label.get(calculation_label_key(label), [])
        observed = matching[0] if len(matching) == 1 else {}
        name = calculation_label_key(label) if label is not None else "this calculation"
        checks.extend(
            (
                ToolCheck(
                    kind="calculator_arguments",
                    passed=_expression_key(observed.get("expression"))
                    == _expression_key(expectation.expression),
                    detail=f"The expression for {name} must match ({expectation.expression}).",
                ),
                ToolCheck(
                    kind="calculator_result",
                    passed=_result_value(observed.get("value")) == expectation.value,
                    detail=f"The result for {name} must equal {expectation.value:f}.",
                ),
            )
        )
    return checks


def evaluate_tool_behavior(
    expectation: ToolExpectation,
    tool_results: Sequence[ToolResult],
    tool_rejections: Sequence[str] = (),
) -> ToolBehaviorResult:
    """Compare observed calls and their order to source-derived expectations."""
    checks = []
    positions: dict[str, list[int]] = {}
    for index, result in enumerate(tool_results):
        positions.setdefault(result.tool_id, []).append(index)
    lookups = positions.get("csv_lookup", [])
    calculators = positions.get("calculator", [])
    if expectation.csv_lookup is not None:
        checks.extend(_csv_checks(expectation.csv_lookup, [tool_results[i] for i in lookups]))
    if expectation.calculations:
        checks.extend(
            _calculator_checks(expectation.calculations, [tool_results[i] for i in calculators])
        )
    if expectation.csv_lookup is not None and expectation.calculations and lookups and calculators:
        checks.append(
            ToolCheck(
                kind="tool_order",
                passed=lookups[-1] < calculators[0],
                detail="The CSV lookup must finish before the calculator is called.",
            )
        )
    for tool in expectation.forbidden_tools:
        count = len(positions.get(tool, []))
        checks.append(
            ToolCheck(
                kind="forbidden_tool",
                passed=count == 0,
                detail=f"Expected no {tool} calls and observed {count}.",
            )
        )
    if tool_rejections:
        checks.append(
            ToolCheck(
                kind="rejected_call",
                passed=False,
                detail=f"{len(tool_rejections)} tool call attempt(s) were rejected.",
            )
        )
    return ToolBehaviorResult(
        outcome="pass" if all(check.passed for check in checks) else "fail", checks=checks
    )
