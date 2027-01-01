"""Fit tool evidence into the LLM context window before answer synthesis.

Only the copy placed in the prompt is shortened. The pipeline still returns, audits and scores
the full evidence.
"""
import copy
import json
import re
from typing import Any, Dict, List, Tuple

# Bulky fields the answer does not need: IDs are repeated in the rows, and the edge list of a
# blast radius is several times larger than the impacted applications themselves.
AUXILIARY_FIELDS = ("dependency_edges", "evidence_ids", "executed_sql", "latency_ms")
MAX_NESTED_ITEMS = 5

_TOKEN_PIECES = re.compile(r"\d|[A-Za-z]+|[^\w\s]+|_")


def estimate_tokens(text: str) -> int:
    """Conservative token estimate that needs no tokenizer.

    A plain characters-per-token ratio is unsafe here: Qwen spends one token per digit, so
    ID-heavy evidence is about twice as dense as prose.
    """
    return sum(1 + (len(piece) - 1) // 6 for piece in _TOKEN_PIECES.findall(text))


def to_json(evidence: Dict[str, Any]) -> str:
    return json.dumps(evidence, separators=(",", ":"), ensure_ascii=False)


def _shorten_nested_lists(row: Any) -> Any:
    if not isinstance(row, dict):
        return row
    short = {}
    for key, value in row.items():
        if isinstance(value, list) and len(value) > MAX_NESTED_ITEMS:
            short[key] = value[:MAX_NESTED_ITEMS]
            short[f"{key}_total"] = len(value)
        else:
            short[key] = value
    return short


def fit_evidence(evidence: Dict[str, Any], max_tokens: int) -> Tuple[str, List[str]]:
    """Return (evidence JSON within max_tokens, notes on lists that were cut).

    Steps, each applied only if the evidence is still too large:
      1. drop auxiliary fields
      2. shorten ID lists nested inside rows, keeping their totals
      3. cut the largest row list from the end, so ranked results keep their top items
    """
    text = to_json(evidence)
    if estimate_tokens(text) <= max_tokens:
        return text, []

    trimmed = copy.deepcopy(evidence)
    sections = [s for s in trimmed.values() if isinstance(s, dict)]
    for section in sections:
        for field in AUXILIARY_FIELDS:
            section.pop(field, None)
    text = to_json(trimmed)
    if estimate_tokens(text) <= max_tokens:
        return text, []

    for section in sections:
        for key, value in section.items():
            if isinstance(value, list):
                section[key] = [_shorten_nested_lists(row) for row in value]

    totals: Dict[Tuple[int, str], int] = {}
    while estimate_tokens(text := to_json(trimmed)) > max_tokens:
        candidates = [
            (estimate_tokens(json.dumps(value)), i, key)
            for i, section in enumerate(sections)
            for key, value in section.items()
            if isinstance(value, list) and len(value) > 1
        ]
        if not candidates:
            break
        _, i, key = max(candidates)
        rows = sections[i][key]
        totals.setdefault((i, key), len(rows))
        sections[i][key] = rows[: max(1, min(len(rows) - 1, int(len(rows) * 0.95)))]

    notes = [f"{key}: first {len(sections[i][key])} of {total}" for (i, key), total in totals.items()]
    return text, notes
