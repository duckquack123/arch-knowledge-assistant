#!/usr/bin/env python3
"""Fetch real technology lifecycle data from endoflife.date and write a pinned snapshot.

Source: https://endoflife.date (data licensed MIT, https://github.com/endoflife-date/endoflife.date)

The output snapshot (data/real/endoflife_snapshot.json) is committed to the repo so that
`scripts/generate_data.py` stays reproducible and works offline. Re-run this script only
when you deliberately want to refresh the lifecycle data.

What is real vs. curated:
- version           -> real: latest patch release of the cycle (falls back to the cycle name)
- support_end_date  -> real: the cycle's `eol` date (end of standard/security support);
                       NULL when the vendor has announced no end date
- extended_support  -> real: kept in the snapshot for provenance (not loaded into SQLite)
- status            -> curated: the synthetic organization's policy classification
                       (Approved / Deprecated / Prohibited), as defined in docs/standards/
- id, name, category, vendor -> curated, unchanged from the original synthetic catalog so
                       existing evaluation questions and standards references stay valid
"""

import argparse
import json
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT = REPO_ROOT / "data" / "real" / "endoflife_snapshot.json"
API_URL = "https://endoflife.date/api/{product}.json"

# (id, name, category, vendor, policy_status, endoflife.date product, cycle)
# product=None means endoflife.date does not track the technology.
TECH_SOURCES = [
    ("TECH-001", "Java 11", "Language", "Oracle", "Deprecated", "oracle-jdk", "11"),
    ("TECH-002", "Java 17", "Language", "Oracle", "Approved", "oracle-jdk", "17"),
    ("TECH-003", "Java 21", "Language", "Oracle", "Approved", "oracle-jdk", "21"),
    ("TECH-004", "Java 8", "Language", "Oracle", "Prohibited", "oracle-jdk", "8"),
    ("TECH-005", "Python 3.8", "Language", "Python Software Foundation", "Deprecated", "python", "3.8"),
    ("TECH-006", "Python 3.10", "Language", "Python Software Foundation", "Approved", "python", "3.10"),
    ("TECH-007", "Python 3.11", "Language", "Python Software Foundation", "Approved", "python", "3.11"),
    ("TECH-008", "TypeScript", "Language", "Microsoft", "Approved", None, None),
    ("TECH-009", "Go", "Language", "Google", "Approved", "go", "1.22"),
    ("TECH-010", "Oracle 12c", "Database", "Oracle", "Prohibited", "oracle-database", "12.2"),
    ("TECH-011", "Oracle 19c", "Database", "Oracle", "Approved", "oracle-database", "19"),
    ("TECH-012", "PostgreSQL 12", "Database", "PostgreSQL Global Dev Group", "Deprecated", "postgresql", "12"),
    ("TECH-013", "PostgreSQL 15", "Database", "PostgreSQL Global Dev Group", "Approved", "postgresql", "15"),
    ("TECH-014", "PostgreSQL 16", "Database", "PostgreSQL Global Dev Group", "Approved", "postgresql", "16"),
    # SQL Server 2012 = internal version 11.0; SP4 is the final supported servicing line.
    ("TECH-015", "Microsoft SQL Server 2012", "Database", "Microsoft", "Prohibited", "mssqlserver", "11.0-sp4"),
    ("TECH-016", "Microsoft SQL Server 2019", "Database", "Microsoft", "Approved", "mssqlserver", "15.0"),
    ("TECH-017", "Redis", "Database", "Redis Ltd", "Approved", "redis", "7.2"),
    ("TECH-018", "MongoDB 4.4", "Database", "MongoDB Inc", "Deprecated", "mongodb", "4.4"),
    ("TECH-019", "MongoDB 6.0", "Database", "MongoDB Inc", "Approved", "mongodb", "6.0"),
    ("TECH-020", "Apache Kafka 2.8", "Middleware", "Apache Software Foundation", "Deprecated", "apache-kafka", "2.8"),
    ("TECH-021", "Apache Kafka 3.6", "Middleware", "Apache Software Foundation", "Approved", "apache-kafka", "3.6"),
    ("TECH-022", "RabbitMQ 3.8", "Middleware", "Broadcom", "Prohibited", "rabbitmq", "3.8"),
    ("TECH-023", "RabbitMQ 3.12", "Middleware", "Broadcom", "Approved", "rabbitmq", "3.12"),
    ("TECH-024", "IBM MQ 9.1", "Middleware", "IBM", "Deprecated", "ibm-mq", "9.1"),
    ("TECH-025", "IBM MQ 9.3", "Middleware", "IBM", "Approved", "ibm-mq", "9.3"),
    ("TECH-026", "Spring Boot 2.7", "Framework", "Broadcom", "Deprecated", "spring-boot", "2.7"),
    ("TECH-027", "Spring Boot 3.2", "Framework", "Broadcom", "Approved", "spring-boot", "3.2"),
    ("TECH-028", "Django 3.2", "Framework", "Django Software Foundation", "Deprecated", "django", "3.2"),
    ("TECH-029", "Django 4.2", "Framework", "Django Software Foundation", "Approved", "django", "4.2"),
    ("TECH-030", "React 16", "Framework", "Meta", "Prohibited", "react", "16"),
    ("TECH-031", "React 18", "Framework", "Meta", "Approved", "react", "18"),
    ("TECH-032", "Angular 12", "Framework", "Google", "Prohibited", "angular", "12"),
    ("TECH-033", "Angular 17", "Framework", "Google", "Approved", "angular", "17"),
    ("TECH-034", "Node.js 14", "Framework", "OpenJS Foundation", "Prohibited", "nodejs", "14"),
    ("TECH-035", "Node.js 18", "Framework", "OpenJS Foundation", "Approved", "nodejs", "18"),
    ("TECH-036", "Node.js 20", "Framework", "OpenJS Foundation", "Approved", "nodejs", "20"),
    ("TECH-037", "Windows Server 2012", "Operating System", "Microsoft", "Prohibited", "windows-server", "2012"),
    ("TECH-038", "Windows Server 2022", "Operating System", "Microsoft", "Approved", "windows-server", "2022"),
    ("TECH-039", "CentOS 7", "Operating System", "CentOS Project", "Prohibited", "centos", "7"),
    ("TECH-040", "Red Hat Enterprise Linux 8", "Operating System", "Red Hat", "Approved", "rhel", "8"),
    ("TECH-041", "Red Hat Enterprise Linux 9", "Operating System", "Red Hat", "Approved", "rhel", "9"),
    ("TECH-042", "Docker", "Middleware", "Docker Inc", "Approved", "docker-engine", "25.0"),
    ("TECH-043", "Kubernetes", "Middleware", "Cloud Native Computing Foundation", "Approved", "kubernetes", "1.28"),
]

# Versions for technologies endoflife.date does not track (no support date is invented for them).
CURATED_VERSIONS = {"TECH-008": "5.3.3"}


def _date_or_none(value):
    """endoflife.date uses ISO dates, or booleans when no date is announced."""
    return value if isinstance(value, str) else None


def fetch_product(product: str, timeout: float) -> list:
    req = urllib.request.Request(
        API_URL.format(product=product),
        headers={"User-Agent": "arch-knowledge-assistant-data-fetcher", "Accept": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def build_snapshot(timeout: float = 30.0) -> dict:
    products = sorted({p for *_, p, _ in TECH_SOURCES if p})
    cycles_by_product = {}
    for product in products:
        print(f"Fetching {product} ...")
        cycles_by_product[product] = {str(c["cycle"]): c for c in fetch_product(product, timeout)}

    technologies = []
    for tech_id, name, category, vendor, status, product, cycle in TECH_SOURCES:
        if product is None:
            technologies.append({
                "id": tech_id, "name": name, "category": category, "vendor": vendor,
                "status": status, "version": CURATED_VERSIONS[tech_id], "support_end_date": None,
                "source": "curated (not tracked by endoflife.date)",
            })
            continue

        record = cycles_by_product[product].get(cycle)
        if record is None:
            raise SystemExit(
                f"Cycle '{cycle}' not found for product '{product}' ({tech_id} {name}). "
                f"Available: {sorted(cycles_by_product[product])[:30]}"
            )
        technologies.append({
            "id": tech_id,
            "name": name,
            "category": category,
            "vendor": vendor,
            "status": status,
            "version": (record.get("latest") or cycle).split()[0],
            "support_end_date": _date_or_none(record.get("eol")),
            "source": "endoflife.date",
            "endoflife": {
                "product": product,
                "cycle": cycle,
                "release_date": _date_or_none(record.get("releaseDate")),
                "active_support_end": _date_or_none(record.get("support")),
                "eol": record.get("eol"),
                "extended_support_end": record.get("extendedSupport"),
                "link": record.get("link"),
                "url": f"https://endoflife.date/{product}",
            },
        })

    return {
        "source": "https://endoflife.date",
        "license": "MIT (https://github.com/endoflife-date/endoflife.date/blob/master/LICENSE)",
        "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "notes": (
            "version and support_end_date are real vendor lifecycle data; status is the synthetic "
            "organization's policy classification; support_end_date is null when no end date is announced."
        ),
        "technologies": technologies,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--timeout", type=float, default=30.0)
    args = parser.parse_args()

    try:
        snapshot = build_snapshot(timeout=args.timeout)
    except OSError as e:
        sys.exit(f"Failed to fetch from endoflife.date: {e}")

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(snapshot, indent=2) + "\n", encoding="utf-8")
    real = sum(1 for t in snapshot["technologies"] if t["source"] == "endoflife.date")
    print(f"Wrote {len(snapshot['technologies'])} technologies ({real} from endoflife.date) to {args.output}")


if __name__ == "__main__":
    main()
