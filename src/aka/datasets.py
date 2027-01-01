"""The datasets the assistant can answer questions about.

synthetic  an invented bank: applications, owners, lifecycle, standards, role masking
gitlab     real: the service catalog GitLab publishes for GitLab.com (see aka.gitlab)
"""
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Optional, Tuple


@dataclass(frozen=True)
class DatasetProfile:
    key: str
    label: str
    graph_tools: Tuple[str, ...]
    # The synthetic bank has owner and criticality fields that some roles may not see
    has_restricted_fields: bool = True
    has_standards: bool = True
    # Reply when the question needs a field the dataset does not have; None if not applicable
    not_recorded_message: Optional[str] = None
    # Questions matching this need a field the dataset lacks; checked before the LLM router
    not_recorded_pattern: Optional[str] = None
    # Questions matching this filter on a recorded field; sent to SQL before the LLM router
    sql_pattern: Optional[str] = None
    # Added to the answer prompt, and to "nothing depends on X" answers
    answer_note: str = ""
    no_dependency_note: str = ""


SYNTHETIC = DatasetProfile(
    key="synthetic",
    label="Synthetic bank (invented)",
    graph_tools=(
        "downstream_impact", "upstream_dependencies", "shortest_dependency_path",
        "lifecycle_risk", "apps_by_technology",
    ),
    # Technologies by current status. Questions about what the standards allow still go to the router.
    sql_pattern=(
        r"^(?!.*\b(standards?|polic(y|ies)|clauses?|require\w*|depend\w*)\b)"
        r"(?=.*\btechnolog(y|ies)\b)(?=.*\b(currently|marked|status|listed|flagged)\b)"
        r".*\b(approved|deprecated|prohibited)\b"
    ),
)
DATASET_KEYS = ("synthetic", "gitlab")


@lru_cache(maxsize=None)
def get_pipeline(key: str) -> Any:
    """Pipeline for a dataset; built on first use."""
    if key == "synthetic":
        from aka.pipeline import pipeline
        return pipeline
    if key == "gitlab":
        from aka.gitlab import build_pipeline
        return build_pipeline()
    raise ValueError(f"Unknown dataset '{key}'. Choose one of {DATASET_KEYS}.")
