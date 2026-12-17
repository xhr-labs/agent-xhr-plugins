"""Comparisons a person states in a Workflow request.

A request names a condition either symbolically ("days > 5", "leave_type ==
'Sick'") or in plain English about the requested duration ("more than 5 days",
"under 8 days", "8 days or more"). Validation compares these with the graph's
gateway conditions, so each phrase maps to exactly one operator.
"""
from __future__ import annotations

import ast
import re
from typing import NamedTuple


class Comparison(NamedTuple):
    field: str
    operator: str
    value: str


OPPOSITE_OPERATOR = {">": "<=", ">=": "<", "<": ">=", "<=": ">", "==": "!=", "!=": "=="}

# Words the symbolic pattern reads as a field when a correction names none,
# as in "update condition to > 2" or "doi dieu kien thanh > 3".
UNNAMED_FIELDS = frozenset({"to", "is", "be", "as", "into", "than", "thanh", "la", "sang"})

SYMBOLIC_COMPARISON = re.compile(
    r"\b(?:request\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*(>=|<=|>|<|==|!=)\s*"
    r"(-?\d+(?:\.\d+)?|'(?:\\.|[^'\\])*'|\"(?:\\.|[^\"\\])*\"|true|false)",
    re.IGNORECASE,
)

_NUMBER = r"(\d+(?:\.\d+)?)"
_DAYS = r"days?(?:\s+off)?"
# "days are", "requested days is", "number of days off": the duration named
# before the phrase, as in "requested days are more than 5".
_DAYS_SUBJECT = r"(?:number\s+of\s+)?(?:request(?:ed)?\s+)?" + _DAYS + r"\s+(?:is\s+|are\s+)?"

# Phrases placed before the number. Negated phrases come first: "no more than"
# must not also read as "more than".
_LEADING_PHRASES: tuple[tuple[str, str], ...] = (
    (">=", r"(?:no|not)\s+(?:less|fewer|shorter)\s+than|at\s+least|a\s+minimum\s+of|minimum\s+of"),
    ("<=", r"(?:no|not)\s+(?:more|greater|longer)\s+than|at\s+most|up\s+to|a\s+maximum\s+of|maximum\s+of"),
    ("<", r"(?:less|fewer|shorter)\s+than|under|below"),
    (">", r"(?:more|greater|longer)\s+than|over|above|exceeding|exceeds"),
)
# Phrases placed after the number: "8 days or more", "5 or fewer".
_TRAILING_PHRASES: tuple[tuple[str, str], ...] = (
    (">=", r"or\s+(?:more|longer|above|over)"),
    ("<=", r"or\s+(?:fewer|less|shorter|below|under)"),
)


def _duration_patterns() -> list[tuple[str, re.Pattern[str]]]:
    patterns = []
    for operator, phrase in _LEADING_PHRASES:
        patterns.append((operator, re.compile(rf"\b(?:{phrase})\s+{_NUMBER}\s+{_DAYS}\b", re.IGNORECASE)))
        patterns.append((operator, re.compile(rf"\b{_DAYS_SUBJECT}(?:{phrase})\s+{_NUMBER}\b", re.IGNORECASE)))
    for operator, phrase in _TRAILING_PHRASES:
        patterns.append((operator, re.compile(rf"\b{_NUMBER}\s+{_DAYS}\s+{phrase}\b", re.IGNORECASE)))
        patterns.append((operator, re.compile(rf"\b{_DAYS_SUBJECT}{_NUMBER}\s+{phrase}\b", re.IGNORECASE)))
        patterns.append((operator, re.compile(rf"\b{_NUMBER}\s+{phrase}\s+{_DAYS}\b", re.IGNORECASE)))
    patterns.append((">=", re.compile(rf"\b{_NUMBER}\+\s*{_DAYS}\b", re.IGNORECASE)))
    return patterns


_DURATION_PATTERNS = _duration_patterns()


def comparison_spans(text: str) -> list[tuple[Comparison, int, int]]:
    """Each stated comparison with its position, in reading order.

    A span already claimed by an earlier phrase is not read again, so
    "no more than 3 days" yields only "<= 3".
    """
    found: list[tuple[Comparison, int, int]] = []
    claimed: list[tuple[int, int]] = []

    def free(start: int, end: int) -> bool:
        return all(end <= taken_start or start >= taken_end for taken_start, taken_end in claimed)

    for match in SYMBOLIC_COMPARISON.finditer(text):
        field, operator, value = match.groups()
        if value.startswith(("'", '"')):
            try:
                value = ast.literal_eval(value)
            except (SyntaxError, ValueError):
                value = value[1:-1]
        found.append((Comparison(field.lower(), operator, str(value)), match.start(), match.end()))
        claimed.append((match.start(), match.end()))
    for operator, pattern in _DURATION_PATTERNS:
        for match in pattern.finditer(text):
            if free(match.start(), match.end()):
                found.append((Comparison("days", operator, match.group(1)), match.start(), match.end()))
                claimed.append((match.start(), match.end()))
    return sorted(found, key=lambda item: item[1])


def requested_comparisons(text: str) -> set[Comparison]:
    return {comparison for comparison, _, _ in comparison_spans(text)}


def stated_in(comparison: tuple[str, str, str], others: set[tuple[str, str, str]]) -> bool:
    """Whether `others` state this comparison.

    A comparison without a real field name ("to < 8") fixes only the operator
    and value, so it matches the same operator and value on any field.
    """
    field, operator, value = comparison
    if comparison in others:
        return True
    return field in UNNAMED_FIELDS and any(op == operator and val == value for _, op, val in others)


def complement(comparison: Comparison) -> Comparison:
    return Comparison(comparison.field, OPPOSITE_OPERATOR[comparison.operator], comparison.value)


_CLAUSE_BOUNDARY = re.compile(r"[,;]\s*|\s+(?:with|and|while|whereas|but)\s+", re.IGNORECASE)


def complementary_clauses(text: str) -> tuple[str, str] | None:
    """Split "A for <comparison>, B for <its complement>" into its two outcomes.

    Plain wording often states both branches without "if"/"otherwise", e.g.
    "requests under 8 days require manager approval, with automatic approval
    for 8 days or more". Returns None unless exactly two complementary
    comparisons appear, separated by a clause boundary.
    """
    spans = comparison_spans(text)
    if len(spans) != 2 or spans[1][0] != complement(spans[0][0]):
        return None
    between = text[spans[0][2]:spans[1][1]]
    boundaries = list(_CLAUSE_BOUNDARY.finditer(between))
    if not boundaries:
        return None
    cut = spans[0][2] + boundaries[-1].start()
    return text[:cut], text[cut:]


def symbolic(comparison: Comparison) -> str:
    return f"{comparison.field} {comparison.operator} {comparison.value}"
