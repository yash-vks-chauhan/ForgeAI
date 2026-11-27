"""Read-only tools available to generated agents."""

from __future__ import annotations

import ast
import operator
import re
from collections.abc import Collection
from dataclasses import asdict, dataclass
from datetime import date, datetime
from decimal import Decimal, DecimalException, localcontext
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, ValidationError

if TYPE_CHECKING:
    from forgeai.documents import Corpus


TOOL_DESCRIPTIONS = {
    "csv_lookup": "Look up an exact item, identifier, or value in a CSV supplied with the brief.",
    "calculator": "Perform exact decimal arithmetic when an answer requires a calculation.",
    "current_date": "Get the current calendar date in an IANA time zone.",
    "weather_forecast": "Get a two-day public weather forecast for known latitude and longitude.",
}
TOOL_IDS = tuple(TOOL_DESCRIPTIONS)
WEATHER_ENDPOINT = "https://api.open-meteo.com/v1/forecast"
WEATHER_FIELDS = ("temperature_2m_max", "temperature_2m_min", "precipitation_sum")
DECIMAL_LITERAL = re.compile(r"(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)")
MAX_CALCULATIONS = 4
MAX_EXPRESSION_LENGTH = 128
MAX_LABEL_LENGTH = 32
MAX_CALCULATOR_RESULT = Decimal("1e12")
CALCULATION_LABEL = re.compile(r"[A-Za-z][A-Za-z0-9 _-]{0,31}")
BINARY_OPERATORS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
}
UNARY_OPERATORS = {ast.UAdd: operator.pos, ast.USub: operator.neg}


class ToolError(ValueError):
    """A selected tool rejected its arguments or could not complete its work."""


class ToolArgumentsError(ToolError):
    """A proposed call did not satisfy the selected tool's argument contract."""

    def __init__(self, tool_id: str, fields: Collection[str], detail: str | None = None) -> None:
        self.fields = frozenset(fields)
        super().__init__(
            detail or f"Invalid arguments for {tool_id}: {len(self.fields)} field error(s)."
        )


class _ToolArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _CsvLookupArgs(_ToolArguments):
    document_id: str = Field(min_length=1, max_length=128)
    column: str = Field(min_length=1, max_length=256)
    value: str = Field(min_length=1, max_length=256)


class _CalculatorArgs(_ToolArguments):
    expression: str = Field(
        min_length=1,
        max_length=MAX_CALCULATIONS * (MAX_LABEL_LENGTH + MAX_EXPRESSION_LENGTH + 2),
    )


class _DateArgs(_ToolArguments):
    timezone: str = Field(default="Asia/Kolkata", min_length=1, max_length=128)


class _WeatherArgs(_ToolArguments):
    latitude: float = Field(ge=-90, le=90, allow_inf_nan=False)
    longitude: float = Field(ge=-180, le=180, allow_inf_nan=False)


ARGUMENT_MODELS = {
    "csv_lookup": _CsvLookupArgs,
    "calculator": _CalculatorArgs,
    "current_date": _DateArgs,
    "weather_forecast": _WeatherArgs,
}


class _DailyForecast(BaseModel):
    time: tuple[date, date]
    temperature_2m_max: tuple[FiniteFloat | None, FiniteFloat | None]
    temperature_2m_min: tuple[FiniteFloat | None, FiniteFloat | None]
    precipitation_sum: tuple[FiniteFloat | None, FiniteFloat | None]


@dataclass(frozen=True)
class ToolResult:
    tool_id: str
    data: dict[str, object]
    citations: tuple[str, ...]

    def as_record(self) -> dict[str, object]:
        return asdict(self)


def _decimal_value(node: ast.AST, expression: str) -> Decimal:
    if isinstance(node, ast.Constant):
        raw = ast.get_source_segment(expression, node)
        if raw is not None and DECIMAL_LITERAL.fullmatch(raw):
            return Decimal(raw)
    elif isinstance(node, ast.BinOp) and type(node.op) in BINARY_OPERATORS:
        return BINARY_OPERATORS[type(node.op)](
            _decimal_value(node.left, expression), _decimal_value(node.right, expression)
        )
    elif isinstance(node, ast.UnaryOp) and type(node.op) in UNARY_OPERATORS:
        return UNARY_OPERATORS[type(node.op)](_decimal_value(node.operand, expression))
    raise ToolError("Calculator accepts decimal numbers, parentheses, and + - * /.")


def _decimal_text(number: Decimal) -> str:
    return "0" if number.is_zero() else format(number.normalize(), "f")


def calculation_label_key(label: str) -> str:
    return " ".join(re.split(r"[-_\s]+", label.strip().casefold()))


def _evaluate_expression(expression: str, *, include_components: bool = True) -> dict[str, object]:
    if len(expression) > MAX_EXPRESSION_LENGTH:
        raise ToolError("Calculator expression is too long.")
    expression = expression.strip()
    try:
        parsed = ast.parse(expression, mode="eval")
        if sum(1 for _ in ast.walk(parsed)) > 40:
            raise ToolError("Calculator expression is too complex.")
        with localcontext() as context:
            context.prec = 28
            context.Emax = 16
            context.Emin = -16
            number = _decimal_value(parsed.body, expression)
            if not number.is_finite() or abs(number) > MAX_CALCULATOR_RESULT:
                raise ToolError("Calculator result is outside the supported range.")
            data: dict[str, object] = {"expression": expression, "value": _decimal_text(number)}
            if (
                include_components
                and isinstance(parsed.body, ast.BinOp)
                and isinstance(parsed.body.op, (ast.Add, ast.Sub))
            ):
                data["components"] = [
                    {
                        "expression": ast.get_source_segment(expression, operand),
                        "value": _decimal_text(_decimal_value(operand, expression)),
                    }
                    for operand in (parsed.body.left, parsed.body.right)
                ]
    except (SyntaxError, DecimalException) as error:
        raise ToolError("Calculator could not evaluate the expression.") from error
    return data


def _calculate(args: _CalculatorArgs) -> ToolResult:
    if "=" not in args.expression:
        data = _evaluate_expression(args.expression)
    else:
        lines = args.expression.strip().splitlines()
        if not 1 <= len(lines) <= MAX_CALCULATIONS:
            raise ToolError(f"Use at most {MAX_CALCULATIONS} labeled calculator expressions.")
        results = []
        seen = set()
        for line in lines:
            raw_label, separator, expression = line.partition("=")
            label = raw_label.strip()
            key = calculation_label_key(label)
            if not separator or not CALCULATION_LABEL.fullmatch(label) or key in seen:
                raise ToolError(
                    "Use a distinct label followed by = and one expression on each line."
                )
            seen.add(key)
            item = _evaluate_expression(expression, include_components=False)
            results.append({"label": label, **item})
        data = {"results": results}
    return ToolResult("calculator", data, ("tool:calculator",))


def _current_date(args: _DateArgs) -> ToolResult:
    try:
        timezone = ZoneInfo(args.timezone)
    except (ValueError, ZoneInfoNotFoundError) as error:
        raise ToolError("Current date requires a valid IANA time zone.") from error
    return ToolResult(
        "current_date",
        {"date": datetime.now(timezone).date().isoformat(), "timezone": timezone.key},
        ("tool:current_date",),
    )


def _weather(args: _WeatherArgs) -> ToolResult:
    try:
        response = httpx.get(
            WEATHER_ENDPOINT,
            params={
                "latitude": args.latitude,
                "longitude": args.longitude,
                "daily": ",".join(WEATHER_FIELDS),
                "forecast_days": 2,
                "timezone": "UTC",
                "temperature_unit": "celsius",
                "precipitation_unit": "mm",
            },
            follow_redirects=False,
            timeout=5.0,
        )
        response.raise_for_status()
        daily = _DailyForecast.model_validate(response.json()["daily"])
        forecasts = daily.model_dump(mode="json")
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
        raise ToolError("Weather service could not supply a forecast.") from error
    return ToolResult(
        "weather_forecast",
        {
            "latitude": args.latitude,
            "longitude": args.longitude,
            "timezone": "UTC",
            "temperature_unit": "C",
            "precipitation_unit": "mm",
            "forecast": forecasts,
        },
        ("tool:weather_forecast",),
    )


class ToolRegistry:
    """Run the selected tools for one agent and its supplied corpus."""

    def __init__(self, corpus: Corpus, allowed: Collection[str]) -> None:
        self.corpus = corpus
        self.allowed = frozenset(allowed)
        unknown = self.allowed.difference(TOOL_IDS)
        if unknown:
            raise ToolError(f"Unknown tools in agent definition: {', '.join(sorted(unknown))}")

    def _csv_lookup(self, args: _CsvLookupArgs) -> ToolResult:
        rows = self.corpus.csv_rows.get(args.document_id)
        if rows is None:
            raise ToolArgumentsError(
                "csv_lookup",
                ("document_id", "column"),
                "CSV lookup received an unknown CSV document ID.",
            )
        document = next(item for item in self.corpus.documents if item.id == args.document_id)
        column = args.column
        if column not in document.columns:
            candidates = [name for name in document.columns if name.casefold() == column.casefold()]
            if len(candidates) != 1:
                raise ToolArgumentsError(
                    "csv_lookup", ("column",), "CSV lookup requires an unambiguous column."
                )
            column = candidates[0]
        value = args.value.strip().casefold()
        if not value:
            raise ToolArgumentsError(
                "csv_lookup", ("value",), "CSV lookup requires a nonblank value."
            )
        matches = [row for row in rows if row.values[column].strip().casefold() == value]
        return ToolResult(
            "csv_lookup",
            {
                "document_id": args.document_id,
                "column": column,
                "value": args.value,
                "match_count": len(matches),
                "matches": [row.values for row in matches[:5]],
            },
            tuple(row.chunk_id for row in matches[:5]),
        )

    def argument_model(self, tool_id: str) -> type[BaseModel]:
        if tool_id not in self.allowed:
            raise ToolError(f"Tool {tool_id!r} is not selected for this agent.")
        return ARGUMENT_MODELS[tool_id]

    def run(self, tool_id: str, arguments: dict[str, object]) -> ToolResult:
        if tool_id not in self.allowed:
            raise ToolError(f"Tool {tool_id!r} is not selected for this agent.")
        try:
            if tool_id == "csv_lookup":
                return self._csv_lookup(_CsvLookupArgs.model_validate(arguments))
            if tool_id == "calculator":
                operands = _CalculatorArgs.model_validate(arguments)
                try:
                    return _calculate(operands)
                except ToolError as error:
                    raise ToolArgumentsError(tool_id, ("expression",), str(error)) from error
            if tool_id == "current_date":
                return _current_date(_DateArgs.model_validate(arguments))
            if tool_id == "weather_forecast":
                return _weather(_WeatherArgs.model_validate(arguments))
            raise ToolError(f"Tool {tool_id!r} has no registered implementation.")
        except ValidationError as error:
            fields = [issue["loc"][0] for issue in error.errors() if issue["loc"]]
            raise ToolArgumentsError(
                tool_id,
                fields,
                f"Invalid arguments for {tool_id}: {error.error_count()} field error(s).",
            ) from error
