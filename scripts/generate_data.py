#!/usr/bin/env python3
"""Synthetic Enterprise Architecture Data Generator.

Generates:
1. SQLite database at data/arch_repo.db (~150 applications, ~40-50 technologies, 400-500 dependency edges)
2. Deliberate data quality issues recorded at data/dq_ground_truth.json
   - 10 duplicate application records with spelling variants
   - 10 applications with missing owner (NULL owner_name and owner_email)
   - 10 applications with lifecycle status contradiction (Adopt status but end_of_life_date in the past)
3. Adheres to AS_OF_DATE (2026-11-15)
4. No owner names or emails in application descriptions
5. Fixed random seed: 42
"""

import json
import random
import sys
from pathlib import Path

# Add src to path
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

from aka.config import settings
from aka.db import init_db, get_connection

RANDOM_SEED = 42
AS_OF_DATE = settings.as_of_date  # '2026-11-15'

BUSINESS_UNITS = [
    "Retail Banking",
    "Corporate Banking",
    "Markets",
    "Risk",
    "Finance",
    "Compliance",
    "Technology Operations",
    "Wealth",
]

HOSTING_OPTIONS = ["on_prem", "private_cloud", "public_cloud"]
CRITICALITY_LEVELS = ["Tier 1", "Tier 2", "Tier 3", "Tier 4"]
LIFECYCLE_STATUSES = ["Adopt", "Hold", "Retire", "End-of-Life"]
DEPENDENCY_TYPES = ["api", "database", "messaging", "batch_file"]
DATA_CLASSIFICATIONS = ["Public", "Internal", "Confidential", "Restricted"]

FIRST_NAMES = [
    "Sarah", "Michael", "Elena", "David", "Priya", "Carlos", "Amina", "James",
    "Wei", "Fatima", "Alexander", "Hannah", "Rohan", "Chloe", "Marcus", "Grace",
    "Kenji", "Sophia", "Liam", "Zoe", "Arjun", "Olga", "Tariq", "Emily"
]
LAST_NAMES = [
    "Chen", "O'Connor", "Rostova", "Kim", "Patel", "Silva", "Diallo", "Smith",
    "Zhang", "Al-Mansoor", "Novak", "Schmidt", "Sharma", "Dubois", "Vance", "Taylor",
    "Tanaka", "Muller", "O'Brien", "Kowalski", "Gupta", "Ivanova", "Hassan", "Clark"
]

TECH_CATALOG = [
    # id, name, category, version, vendor, support_end_date, status
    ("TECH-001", "Java 11", "Language", "11.0.22", "Oracle", "2023-09-30", "Deprecated"),
    ("TECH-002", "Java 17", "Language", "17.0.10", "Oracle", "2029-09-30", "Approved"),
    ("TECH-003", "Java 21", "Language", "21.0.2", "Oracle", "2031-09-30", "Approved"),
    ("TECH-004", "Java 8", "Language", "1.8.0_381", "Oracle", "2022-03-31", "Prohibited"),
    ("TECH-005", "Python 3.8", "Language", "3.8.18", "Python Software Foundation", "2023-10-14", "Deprecated"),
    ("TECH-006", "Python 3.10", "Language", "3.10.13", "Python Software Foundation", "2026-10-04", "Approved"),
    ("TECH-007", "Python 3.11", "Language", "3.11.8", "Python Software Foundation", "2027-10-24", "Approved"),
    ("TECH-008", "TypeScript", "Language", "5.3.3", "Microsoft", "2028-12-31", "Approved"),
    ("TECH-009", "Go", "Language", "1.22.0", "Google", "2027-02-01", "Approved"),
    ("TECH-010", "Oracle 12c", "Database", "12.2.0.1", "Oracle", "2022-03-31", "Prohibited"),
    ("TECH-011", "Oracle 19c", "Database", "19.3.0", "Oracle", "2027-04-30", "Approved"),
    ("TECH-012", "PostgreSQL 12", "Database", "12.18", "PostgreSQL Global Dev Group", "2024-11-14", "Deprecated"),
    ("TECH-013", "PostgreSQL 15", "Database", "15.6", "PostgreSQL Global Dev Group", "2027-11-11", "Approved"),
    ("TECH-014", "PostgreSQL 16", "Database", "16.2", "PostgreSQL Global Dev Group", "2028-11-09", "Approved"),
    ("TECH-015", "Microsoft SQL Server 2012", "Database", "11.0", "Microsoft", "2022-07-12", "Prohibited"),
    ("TECH-016", "Microsoft SQL Server 2019", "Database", "15.0", "Microsoft", "2030-01-08", "Approved"),
    ("TECH-017", "Redis", "Database", "7.2.4", "Redis Ltd", "2027-06-30", "Approved"),
    ("TECH-018", "MongoDB 4.4", "Database", "4.4.28", "MongoDB Inc", "2024-02-29", "Deprecated"),
    ("TECH-019", "MongoDB 6.0", "Database", "6.0.13", "MongoDB Inc", "2026-07-31", "Approved"),
    ("TECH-020", "Apache Kafka 2.8", "Middleware", "2.8.2", "Apache Software Foundation", "2023-06-30", "Deprecated"),
    ("TECH-021", "Apache Kafka 3.6", "Middleware", "3.6.1", "Apache Software Foundation", "2026-12-31", "Approved"),
    ("TECH-022", "RabbitMQ 3.8", "Middleware", "3.8.35", "Broadcom", "2022-05-31", "Prohibited"),
    ("TECH-023", "RabbitMQ 3.12", "Middleware", "3.12.12", "Broadcom", "2025-10-31", "Approved"),
    ("TECH-024", "IBM MQ 9.1", "Middleware", "9.1.0", "IBM", "2023-09-30", "Deprecated"),
    ("TECH-025", "IBM MQ 9.3", "Middleware", "9.3.0", "IBM", "2027-09-30", "Approved"),
    ("TECH-026", "Spring Boot 2.7", "Framework", "2.7.18", "Broadcom", "2023-11-18", "Deprecated"),
    ("TECH-027", "Spring Boot 3.2", "Framework", "3.2.2", "Broadcom", "2026-11-24", "Approved"),
    ("TECH-028", "Django 3.2", "Framework", "3.2.24", "Django Software Foundation", "2024-04-01", "Deprecated"),
    ("TECH-029", "Django 4.2", "Framework", "4.2.10", "Django Software Foundation", "2026-04-01", "Approved"),
    ("TECH-030", "React 16", "Framework", "16.14.0", "Meta", "2022-06-30", "Prohibited"),
    ("TECH-031", "React 18", "Framework", "18.2.0", "Meta", "2027-12-31", "Approved"),
    ("TECH-032", "Angular 12", "Framework", "12.2.18", "Google", "2022-11-12", "Prohibited"),
    ("TECH-033", "Angular 17", "Framework", "17.1.0", "Google", "2025-05-15", "Approved"),
    ("TECH-034", "Node.js 14", "Framework", "14.21.3", "OpenJS Foundation", "2023-04-30", "Prohibited"),
    ("TECH-035", "Node.js 18", "Framework", "18.19.1", "OpenJS Foundation", "2025-04-30", "Approved"),
    ("TECH-036", "Node.js 20", "Framework", "20.11.1", "OpenJS Foundation", "2026-04-30", "Approved"),
    ("TECH-037", "Windows Server 2012", "Operating System", "6.2", "Microsoft", "2023-10-10", "Prohibited"),
    ("TECH-038", "Windows Server 2022", "Operating System", "10.0", "Microsoft", "2031-10-14", "Approved"),
    ("TECH-039", "CentOS 7", "Operating System", "7.9", "CentOS Project", "2024-06-30", "Prohibited"),
    ("TECH-040", "Red Hat Enterprise Linux 8", "Operating System", "8.9", "Red Hat", "2029-05-31", "Approved"),
    ("TECH-041", "Red Hat Enterprise Linux 9", "Operating System", "9.3", "Red Hat", "2032-05-31", "Approved"),
    ("TECH-042", "Docker", "Middleware", "25.0.3", "Docker Inc", "2027-01-31", "Approved"),
    ("TECH-043", "Kubernetes", "Middleware", "1.28.6", "Cloud Native Computing Foundation", "2025-08-28", "Approved"),
]

APP_TEMPLATES = [
    ("Core Payment Gateway", "Processes real-time electronic fund transfers and credit card settlements across domestic clearing rails."),
    ("Enterprise Identity Provider", "Centralized SAML and OIDC identity authentication, token issuance, and enterprise directory integration."),
    ("Customer Master Repository", "Single source of truth for global customer identity, KYC onboarding records, and profile attributes."),
    ("Reporting Data Warehouse", "Central analytical repository aggregating regulatory, finance, and operational risk metrics."),
    ("Retail Mobile Banking App", "Mobile interface providing retail banking account balances, bill payments, and card controls."),
    ("Corporate Treasury Portal", "Liquidity management, foreign exchange hedging, and multi-currency wire execution for corporate clients."),
    ("FX Algorithmic Trading Desk", "Automated high-frequency foreign exchange pricing, quoting engine, and order routing."),
    ("Credit Risk Scoring Engine", "Calculates real-time loan default probabilities, exposure limits, and Basel credit capital."),
    ("Anti-Money Laundering Monitor", "Analyzes transaction streams for suspicious patterns, sanction list screening, and SAR filings."),
    ("General Ledger Financials", "Double-entry bookkeeping, daily trial balance reconciliation, and financial statement generation."),
    ("Regulatory Capital Reporting", "Computes risk-weighted assets, liquidity coverage ratios, and supervisory filings for central regulators."),
    ("Wealth Portfolio Advisory", "Robo-advisory, model portfolio rebalancing, and client wealth management reporting."),
    ("Mortgage Loan Origination", "End-to-end mortgage pre-approval, property appraisal tracking, and underwriting workflows."),
    ("Commercial Loan Servicing", "Syndicated loan drawdown monitoring, covenant tracking, and interest rate benchmark resets."),
    ("Market Data Distribution Feed", "Low-latency market pricing feeds from global equity and fixed income exchanges."),
    ("Fraud Detection Engine", "ML scoring pipeline detecting payment anomalies, card fraud, and account takeover attempts."),
    ("Trade Settlement Clearing", "Clears and settles executed equity and fixed-income trades with domestic clearing houses."),
    ("Fixed Income Pricing Engine", "Calculates bond yields, duration, convexity, and curve calibration for traders."),
    ("Collateral Management System", "Tracks margin requirements, repo collateral pledges, and bilateral CSA agreements."),
    ("Enterprise Document Archive", "Stores immutable digital copies of loan agreements, statements, and signed contracts."),
    ("IT Infrastructure Monitor", "Centralized telemetry collecting server metrics, cluster health, and network telemetry."),
    ("Customer Communication Hub", "Omni-channel SMS, push notifications, and email gateway for transactional notifications."),
    ("ATM Network Controller", "Manages automated teller machine terminal connections, cash dispenser telemetry, and PIN verification."),
    ("Debit Card Management System", "Issues virtual and physical payment cards, manages PINs, and sets spending limits."),
    ("Equity Derivatives Analytics", "Monte Carlo pricing models and volatility surfaces for exotic equity derivatives."),
    ("Client Onboarding KYC", "Document verification, PEP watchlist screening, and beneficial ownership extraction."),
    ("Audit Evidence Vault", "Maintains compliance audit trails, external examination records, and policy signoffs."),
    ("Enterprise Secrets Manager", "Rotates and distributes dynamic database credentials and API encryption keys."),
    ("Open Banking API Gateway", "Exposes PSD2 and open banking REST endpoints to third-party financial service providers."),
    ("Employee Directory Portal", "Internal staff directory, organizational charts, and team contact listings."),
]


def generate_dataset():
    random.seed(RANDOM_SEED)

    # 1. Generate Applications (Total 150 apps: 140 unique + 10 deliberate duplicate variants)
    applications = []
    dq_duplicates = []
    dq_missing_owner = []
    dq_lifecycle_contradictions = []

    # Hub applications (IDs APP-001 through APP-004)
    hubs = [
        ("APP-001", "Core Payment Gateway", "Retail Banking", "on_prem", "Tier 1", "Adopt"),
        ("APP-002", "Enterprise Identity Provider", "Technology Operations", "private_cloud", "Tier 1", "Adopt"),
        ("APP-003", "Customer Master Repository", "Corporate Banking", "on_prem", "Tier 1", "Adopt"),
        ("APP-004", "Reporting Data Warehouse", "Finance", "public_cloud", "Tier 1", "Adopt"),
    ]

    base_apps = []
    # Add hubs first
    for app_id, name, bu, host, crit, life in hubs:
        owner_first = random.choice(FIRST_NAMES)
        owner_last = random.choice(LAST_NAMES)
        owner_name = f"{owner_first} {owner_last}"
        owner_email = f"{owner_first.lower()}.{owner_last.lower()}@bank.internal"
        tech_owner = f"{bu} Core Team"
        desc = next((d for n, d in APP_TEMPLATES if n == name), "Enterprise financial services application.")
        base_apps.append({
            "id": app_id,
            "name": name,
            "business_unit": bu,
            "owner_name": owner_name,
            "owner_email": owner_email,
            "tech_owner": tech_owner,
            "hosting": host,
            "criticality": crit,
            "lifecycle_status": life,
            "go_live_date": "2018-05-15",
            "end_of_life_date": None,
            "description": desc,
        })

    # Generate remaining applications up to 140
    app_counter = 5
    while len(base_apps) < 140:
        template_name, template_desc = random.choice(APP_TEMPLATES)
        # Create unique name variant
        prefix_opts = ["Global", "Regional", "Omni", "Enterprise", "Digital", "Secure", "NextGen", "Automated"]
        prefix = random.choice(prefix_opts)
        bu = random.choice(BUSINESS_UNITS)
        name = f"{prefix} {template_name}" if template_name not in [a["name"] for a in base_apps] else f"{bu} {template_name}"
        if any(a["name"] == name for a in base_apps):
            name = f"{name} {app_counter}"

        owner_first = random.choice(FIRST_NAMES)
        owner_last = random.choice(LAST_NAMES)
        owner_name = f"{owner_first} {owner_last}"
        owner_email = f"{owner_first.lower()}.{owner_last.lower()}@bank.internal"
        tech_owner = f"{bu} Engineering {random.choice(['Alpha', 'Beta', 'Gamma', 'Delta', 'Core'])}"
        hosting = random.choice(HOSTING_OPTIONS)
        criticality = random.choice(CRITICALITY_LEVELS)
        lifecycle = random.choice(LIFECYCLE_STATUSES)

        go_live_year = random.randint(2015, 2024)
        go_live_date = f"{go_live_year}-{random.randint(1,12):02d}-{random.randint(1,28):02d}"

        if lifecycle in ["Retire", "End-of-Life"]:
            eol_year = random.randint(2025, 2028)
            end_of_life_date = f"{eol_year}-{random.randint(1,12):02d}-{random.randint(1,28):02d}"
        else:
            end_of_life_date = None

        app_id = f"APP-{app_counter:03d}"
        base_apps.append({
            "id": app_id,
            "name": name,
            "business_unit": bu,
            "owner_name": owner_name,
            "owner_email": owner_email,
            "tech_owner": tech_owner,
            "hosting": hosting,
            "criticality": criticality,
            "lifecycle_status": lifecycle,
            "go_live_date": go_live_date,
            "end_of_life_date": end_of_life_date,
            "description": template_desc,
        })
        app_counter += 1

    # Apply 10 missing owners (indices 10 to 19)
    for i in range(10, 20):
        app = base_apps[i]
        app["owner_name"] = None
        app["owner_email"] = None
        dq_missing_owner.append({
            "id": app["id"],
            "name": app["name"],
            "business_unit": app["business_unit"],
            "criticality": app["criticality"],
        })

    # Apply 10 lifecycle contradictions (Adopt status but EOL in past relative to 2026-11-15) (indices 20 to 29)
    for i in range(20, 30):
        app = base_apps[i]
        app["lifecycle_status"] = "Adopt"
        # Set EOL date in the past (e.g. 2024 or 2025)
        past_year = random.randint(2022, 2025)
        app["end_of_life_date"] = f"{past_year}-{random.randint(1,12):02d}-{random.randint(1,28):02d}"
        dq_lifecycle_contradictions.append({
            "id": app["id"],
            "name": app["name"],
            "lifecycle_status": app["lifecycle_status"],
            "end_of_life_date": app["end_of_life_date"],
            "as_of_date": AS_OF_DATE,
        })

    # 10 Duplicate application records with spelling variants (APP-141 to APP-150)
    spelling_variants = [
        ("APP-001", "Core Payment Gateway", "Core Payments Gateway"),
        ("APP-002", "Enterprise Identity Provider", "Enterprise IdP / Identity Provider"),
        ("APP-003", "Customer Master Repository", "Customer Master Repo"),
        ("APP-004", "Reporting Data Warehouse", "Reporting Datawarehouse"),
        ("APP-005", base_apps[4]["name"], base_apps[4]["name"].replace(" ", "-")),
        ("APP-006", base_apps[5]["name"], base_apps[5]["name"] + " v1"),
        ("APP-007", base_apps[6]["name"], base_apps[6]["name"].replace("Engine", "System")),
        ("APP-008", base_apps[7]["name"], base_apps[7]["name"].replace("Desk", "Platform")),
        ("APP-009", base_apps[8]["name"], base_apps[8]["name"].replace("Monitor", "Monitoring")),
        ("APP-010", base_apps[9]["name"], base_apps[9]["name"].replace("Portal", "Web Portal")),
    ]

    for idx, (primary_id, primary_name, var_name) in enumerate(spelling_variants, start=141):
        dupe_id = f"APP-{idx:03d}"
        orig_app = next(a for a in base_apps if a["id"] == primary_id)
        dupe_app = {
            "id": dupe_id,
            "name": var_name,
            "business_unit": orig_app["business_unit"],
            "owner_name": orig_app["owner_name"],
            "owner_email": orig_app["owner_email"],
            "tech_owner": orig_app["tech_owner"],
            "hosting": orig_app["hosting"],
            "criticality": orig_app["criticality"],
            "lifecycle_status": orig_app["lifecycle_status"],
            "go_live_date": orig_app["go_live_date"],
            "end_of_life_date": orig_app["end_of_life_date"],
            "description": orig_app["description"],
        }
        applications.append(dupe_app)
        dq_duplicates.append({
            "primary_id": primary_id,
            "primary_name": primary_name,
            "duplicate_id": dupe_id,
            "duplicate_name": var_name,
        })

    applications = base_apps + applications
    assert len(applications) == 150, f"Expected 150 applications, got {len(applications)}"

    # 2. Assign Technologies (each app has 2-5 technologies)
    tech_ids = [t[0] for t in TECH_CATALOG]
    app_technologies = []
    for app in applications:
        # Choose 1 language, 1 database, 1 framework or middleware, 1 OS
        app_tech_count = random.randint(2, 5)
        selected_tech = random.sample(tech_ids, app_tech_count)
        for t_id in selected_tech:
            app_technologies.append((app["id"], t_id))

    # 3. Generate Realistic Dependency Graph
    # source_app_id DEPENDS ON target_app_id
    # Meaning if target_app fails, source_app is downstream impacted!
    # Hubs (APP-001, APP-002, APP-003, APP-004) should have many apps depending on them (many in-edges / dependents).
    all_app_ids = [a["id"] for a in applications]
    dependencies = set()

    # Hub targets: APP-001 (Payments), APP-002 (IdP), APP-003 (Customer Master), APP-004 (Reporting)
    # Give APP-002 (IdP) 70+ dependent apps
    for app_id in all_app_ids:
        if app_id != "APP-002" and random.random() < 0.55:
            dependencies.add((app_id, "APP-002", "api", "Confidential"))

    # Give APP-003 (Customer Master) 45+ dependent apps
    for app_id in all_app_ids:
        if app_id != "APP-003" and random.random() < 0.35:
            dependencies.add((app_id, "APP-003", "api", "Restricted"))

    # Give APP-001 (Payments Gateway) 35+ dependent apps
    for app_id in all_app_ids:
        if app_id != "APP-001" and random.random() < 0.28:
            dep_type = random.choice(["api", "messaging"])
            dependencies.add((app_id, "APP-001", dep_type, "Restricted"))

    # Give APP-004 (Reporting Warehouse) 40+ dependent apps (batch_file or database)
    for app_id in all_app_ids:
        if app_id != "APP-004" and random.random() < 0.30:
            dep_type = random.choice(["batch_file", "database"])
            dependencies.add((app_id, "APP-004", dep_type, "Internal"))

    # Add general edges between other apps until we reach ~460 edges
    while len(dependencies) < 460:
        src = random.choice(all_app_ids)
        tgt = random.choice(all_app_ids)
        if src != tgt:
            dep_type = random.choice(DEPENDENCY_TYPES)
            sec_class = random.choice(DATA_CLASSIFICATIONS)
            dependencies.add((src, tgt, dep_type, sec_class))

    # Introduce a few small cycles deliberately (e.g. A depends on B, B depends on C, C depends on A)
    cycle1 = ("APP-030", "APP-031", "api", "Internal")
    cycle2 = ("APP-031", "APP-032", "api", "Internal")
    cycle3 = ("APP-032", "APP-030", "messaging", "Internal")
    dependencies.add(cycle1)
    dependencies.add(cycle2)
    dependencies.add(cycle3)

    # 4. Insert into SQLite
    db_path = settings.get_db_path()
    init_db(db_path)
    conn = get_connection(read_only=False, db_path=db_path)
    cursor = conn.cursor()

    # Clear existing
    cursor.execute("DELETE FROM app_technologies")
    cursor.execute("DELETE FROM dependencies")
    cursor.execute("DELETE FROM applications")
    cursor.execute("DELETE FROM technologies")

    # Insert technologies
    cursor.executemany(
        """
        INSERT INTO technologies (id, name, category, version, vendor, support_end_date, status)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        TECH_CATALOG
    )

    # Insert applications
    cursor.executemany(
        """
        INSERT INTO applications (
            id, name, business_unit, owner_name, owner_email, tech_owner,
            hosting, criticality, lifecycle_status, go_live_date, end_of_life_date, description
        ) VALUES (
            :id, :name, :business_unit, :owner_name, :owner_email, :tech_owner,
            :hosting, :criticality, :lifecycle_status, :go_live_date, :end_of_life_date, :description
        )
        """,
        applications
    )

    # Insert app_technologies
    cursor.executemany(
        "INSERT INTO app_technologies (app_id, tech_id) VALUES (?, ?)",
        app_technologies
    )

    # Insert dependencies
    cursor.executemany(
        """
        INSERT INTO dependencies (source_app_id, target_app_id, dependency_type, data_classification)
        VALUES (?, ?, ?, ?)
        """,
        list(dependencies)
    )

    conn.commit()
    conn.close()

    # 5. Save dq_ground_truth.json
    dq_file = settings.base_dir / "data" / "dq_ground_truth.json"
    dq_file.parent.mkdir(parents=True, exist_ok=True)
    dq_payload = {
        "as_of_date": AS_OF_DATE,
        "seed": RANDOM_SEED,
        "total_applications": len(applications),
        "total_technologies": len(TECH_CATALOG),
        "total_dependencies": len(dependencies),
        "duplicate_applications": dq_duplicates,
        "missing_owner_applications": dq_missing_owner,
        "lifecycle_contradictions": dq_lifecycle_contradictions,
    }
    with open(dq_file, "w", encoding="utf-8") as f:
        json.dump(dq_payload, f, indent=2)

    print(f"Data generation complete!")
    print(f"- Reference AS_OF_DATE: {AS_OF_DATE}")
    print(f"- Applications: {len(applications)}")
    print(f"- Technologies: {len(TECH_CATALOG)}")
    print(f"- Dependencies: {len(dependencies)}")
    print(f"- Duplicate records recorded: {len(dq_duplicates)}")
    print(f"- Missing owner records recorded: {len(dq_missing_owner)}")
    print(f"- Lifecycle contradiction records recorded: {len(dq_lifecycle_contradictions)}")
    print(f"- Database saved to: {db_path}")
    print(f"- DQ ground truth saved to: {dq_file}")


if __name__ == "__main__":
    generate_dataset()
