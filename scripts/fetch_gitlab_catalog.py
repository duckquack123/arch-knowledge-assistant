#!/usr/bin/env python3
"""Save a pinned snapshot of GitLab's public service catalog (real data, MIT licensed).

Source: https://gitlab.com/gitlab-com/runbooks
  services/service-catalog.yml            services, owners, tiers, some dependencies
  metrics-catalog/services/*.jsonnet      `serviceDependencies` of monitored services

Only the fields the assistant uses are kept. Nothing is invented: what GitLab does not publish
is absent from the snapshot. Needs internet access and PyYAML; the snapshot is committed, so this
only has to be re-run to refresh it:
    python scripts/fetch_gitlab_catalog.py [commit-sha]
"""
import json
import re
import sys
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

import yaml

PROJECT = "gitlab-com/runbooks"
API = f"https://gitlab.com/api/v4/projects/{urllib.parse.quote(PROJECT, safe='')}/repository"
RAW = f"https://gitlab.com/{PROJECT}/-/raw"
REAL_DIR = Path(__file__).resolve().parent.parent / "data" / "real"


def get(url: str) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": "catalog-snapshot"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read().decode("utf-8")


def parse_metrics_dependencies(text: str):
    """Return (service, [dependencies]) from one metrics-catalog file, or None.

    Jsonnet needs GitLab's libraries to evaluate, but dependencies are plain `name: true` entries.
    """
    service = re.search(r"\btype\s*[:=]\s*'([^']+)'", text)
    block = re.search(r"\bserviceDependencies\s*[:=]\s*\{(.*?)\}", text, re.S)
    if not (service and block):
        return None
    body = re.sub(r"//.*", "", block.group(1))
    return service.group(1), re.findall(r"'?([\w-]+)'?\s*:\s*true", body)


def main() -> None:
    sha = sys.argv[1] if len(sys.argv) > 1 else json.loads(get(f"{API}/commits?per_page=1"))[0]["id"]
    catalog = yaml.safe_load(get(f"{RAW}/{sha}/services/service-catalog.yml"))["services"]

    files, page = [], 1
    while batch := json.loads(get(f"{API}/tree?path=metrics-catalog/services&ref={sha}&per_page=100&page={page}")):
        files += [f["path"] for f in batch if f["name"].endswith(".jsonnet")]
        page += 1
    with ThreadPoolExecutor(8) as pool:
        texts = list(pool.map(lambda path: get(f"{RAW}/{sha}/{path}"), files))

    declared = {}
    def declare(source, target, where):
        if source != target:
            declared.setdefault((source, target), set()).add(where)

    services = []
    for s in catalog:
        technical = s.get("technical") or {}
        monitors = (s.get("observability") or {}).get("monitors") or {}
        services.append({
            "slug": s["name"],
            "name": s["friendly_name"],
            "tier": s["tier"],
            "owner_team": s["owner"],
            "has_dashboard": bool(monitors.get("primary_grafana_dashboard")),
            "has_logging": bool(technical.get("logging")),
            "has_sre_guide": bool((technical.get("documents") or {}).get("sre_guide")),
            "sla_weighting": ((s.get("business") or {}).get("SLA") or {}).get("overall_sla_weighting"),
        })
        for dependency in technical.get("dependencies") or []:
            if "service" in dependency:
                declare(s["name"], dependency["service"], "service-catalog")
    for parsed in filter(None, map(parse_metrics_dependencies, texts)):
        for target in parsed[1]:
            declare(parsed[0], target, "metrics-catalog")

    snapshot = {
        "source": f"https://gitlab.com/{PROJECT}",
        "commit": sha,
        "retrieved": date.today().isoformat(),
        "license": "MIT, Copyright (c) 2011-2026 GitLab, Inc. (see gitlab_LICENSE.txt)",
        "services": services,
        "dependencies": [
            {"source": a, "target": b, "declared_in": sorted(where)} for (a, b), where in sorted(declared.items())
        ],
    }
    (REAL_DIR / "gitlab_catalog.json").write_text(json.dumps(snapshot, indent=1) + "\n", encoding="utf-8")
    (REAL_DIR / "gitlab_LICENSE.txt").write_text(get(f"{RAW}/{sha}/LICENSE"), encoding="utf-8")
    print(f"{len(services)} services, {len(declared)} dependencies at {sha}")


if __name__ == "__main__":
    main()
