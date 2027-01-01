"""Deterministic checks applied to LLM answers.

The LLM writes the prose, but it sometimes drops rows from a short result list or names an ID
without citing it. Both can be verified against the evidence, so code does it.
"""
import re
from typing import Any, Dict, List, Optional, Set

ID = r"(?:APP|TECH|SVC)-\d{3}|[A-Z]{3,4}-\d+\.\d+"
_FULL_ID = re.compile(rf"^(?:{ID})$")
_ANY_ID = re.compile(rf"\[(?:{ID})\]|(?<![\w-])(?:{ID})(?![\w-]|\.\d)")
ROW_LISTS = {
    "sql_result": "rows",
    "apps_by_technology": "applications",
    "downstream_impact": "impacted_applications",
    "upstream_dependencies": "upstream_applications",
}
_HIDDEN = ("[REDACTED]", None, "")


def evidence_ids(value: Any) -> Set[str]:
    """Every repository ID anywhere in the evidence."""
    if isinstance(value, dict):
        return set().union(*(evidence_ids(v) for v in value.values())) if value else set()
    if isinstance(value, (list, tuple)):
        return set().union(*(evidence_ids(v) for v in value)) if value else set()
    return {value} if isinstance(value, str) and _FULL_ID.match(value) else set()


def cite_ids(answer: str, known: Set[str]) -> str:
    """Put IDs the answer already names, and the evidence contains, into [ID] citation form."""
    def fix(match: "re.Match[str]") -> str:
        text = match.group(0)
        return f"[{text}]" if text in known else text

    return _ANY_ID.sub(fix, answer)


def _names_by_id(value: Any) -> Dict[str, str]:
    names: Dict[str, str] = {}
    if isinstance(value, dict):
        for id_key, name_key in (("id", "name"), ("app_id", "app_name"), ("root_app_id", "root_app_name")):
            if isinstance(value.get(id_key), str) and isinstance(value.get(name_key), str):
                names[value[id_key]] = value[name_key]
    for child in value.values() if isinstance(value, dict) else value if isinstance(value, list) else ():
        names.update(_names_by_id(child))
    return names


def fix_mismatched_ids(answer: str, evidence: Dict[str, Any]) -> str:
    """Correct "[APP-001] Ledger" when the evidence says Ledger is APP-002.

    Both IDs exist, so checking that citations are grounded does not catch this. Only a name directly
    beside the ID counts, and it is left alone unless exactly one ID has that name.
    """
    names = _names_by_id(evidence)
    ids: Dict[str, List[str]] = {}
    for app_id, name in names.items():
        ids.setdefault(name.lower(), []).append(app_id)
    by_length = sorted(ids, key=len, reverse=True)

    def adjacent_name(before: str, after: str) -> Optional[str]:
        before = before.lower().rstrip(" *(:-–")
        after = after.lower().lstrip(" *):-–")
        for name in by_length:
            if before.endswith(name) or re.match(rf"{re.escape(name)}(?!\w)", after):
                return name
        return None

    def fix(line: str) -> str:
        cited = re.findall(rf"\[({ID})\]", line)
        if len(cited) != 1 or cited[0] not in names:
            return line
        before, after = line.split(f"[{cited[0]}]", 1)
        name = adjacent_name(before, after)
        if name is None or name == names[cited[0]].lower() or len(ids[name]) != 1:
            return line
        return f"{before}[{ids[name][0]}]{after}"

    return "\n".join(map(fix, answer.split("\n")))


def collapse_rows(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Merge rows that repeat an ID (SQL joins return one row per technology)."""
    if not rows or not all(isinstance(r, dict) and r.get("id") for r in rows):
        return rows
    merged: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        if row["id"] not in merged:
            merged[row["id"]] = {k: [v] for k, v in row.items()}
            continue
        for key, value in row.items():
            values = merged[row["id"]].setdefault(key, [])
            if value not in values:
                values.append(value)
    return [{k: v[0] if len(v) == 1 else v for k, v in row.items()} for row in merged.values()]


def collapse_evidence(evidence: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(evidence)
    for section, key in ROW_LISTS.items():
        if isinstance(out.get(section), dict) and out[section].get(key):
            out[section] = {**out[section], key: collapse_rows(out[section][key])}
    return out


def _describe(row: Dict[str, Any]) -> str:
    details = []
    for key, value in row.items():
        if key in ("id", "name") or value in _HIDDEN:
            continue
        text = ", ".join(map(str, value)) if isinstance(value, list) else str(value)
        details.append(f"{key.replace('_', ' ')}: {text}")
    name = f" {row['name']}" if row.get("name") else ""
    return f"- [{row['id']}]{name}" + (f" ({'; '.join(details)})" if details else "")


def complete_short_list(
    question: str, answer: str, evidence: Dict[str, Any], max_items: int
) -> Optional[str]:
    """Return a code-written list if the answer leaves out any row of a short result, else None."""
    for section, key in ROW_LISTS.items():
        rows = (evidence.get(section) or {}).get(key) or []
        if not 1 < len(rows) <= max_items or not all(r.get("id") for r in rows):
            continue
        if all(row["id"] in answer for row in rows):
            continue
        found = evidence[section]
        if section == "downstream_impact":
            heading = f"If [{found['root_app_id']}] {found['root_app_name']} fails, {len(rows)} are affected:"
        elif section == "upstream_dependencies":
            heading = f"[{found['app_id']}] {found['app_name']} depends on {len(rows)}:"
        else:
            heading = f"{len(rows)} matching records:"
        clauses = evidence.get("standards", {}).get("clauses", [])
        if clauses:
            clause = next((c for c in clauses if c["clause_id"] in question), clauses[0])
            heading = f"Under [{clause['clause_id']}] ({clause['clause_title']}), {heading}"
        return "\n".join([heading, *map(_describe, rows)])
    return None
