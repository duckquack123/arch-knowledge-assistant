"""Which standards clauses the application inventory can check.

The inventory records lifecycle status and dates, hosting, criticality, technology versions and
support dates, and dependency types. A clause about anything else (tracing, MFA, backups, ...)
can be quoted but not checked: a query for "violators" would only return unrelated applications.
Add a clause here when the data needed to check it is added to the inventory.
"""
import re
from typing import List

CHECKABLE_CLAUSES = {
    "API-2.1",   # dependencies.dependency_type = 'batch_file'
    "CLD-1.2",   # applications.lifecycle_status, hosting
    "DAT-1.1",   # dependencies.data_classification
    "EOL-1.1",   # applications.lifecycle_status
    "EOL-1.3",   # applications.lifecycle_status, end_of_life_date
    "EOL-1.4",   # technologies.support_end_date, applications.criticality
    "EOL-1.5",   # dependencies on End-of-Life applications
    "TECH-1.1", "TECH-1.2", "TECH-1.3", "TECH-1.4",  # technologies.name, version, status
}
_CLAUSE_ID = re.compile(r"\b[A-Z]{3,4}-\d+\.\d+\b")


def uncheckable_clauses(question: str) -> List[str]:
    """Clauses the question names, if none of them can be checked against the inventory."""
    named = sorted(set(_CLAUSE_ID.findall(question.upper())))
    return named if named and not CHECKABLE_CLAUSES & set(named) else []
