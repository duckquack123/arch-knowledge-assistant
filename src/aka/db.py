"""SQLite database initialization, schema definitions, role views, and query helpers."""
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from aka.config import settings

SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

-- 1. Applications table
CREATE TABLE IF NOT EXISTS applications (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    business_unit TEXT NOT NULL,
    owner_name TEXT,
    owner_email TEXT,
    tech_owner TEXT,
    hosting TEXT NOT NULL,
    criticality TEXT NOT NULL,
    lifecycle_status TEXT NOT NULL,
    go_live_date TEXT,
    end_of_life_date TEXT,
    description TEXT
);

-- 2. Technologies table
CREATE TABLE IF NOT EXISTS technologies (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    version TEXT NOT NULL,
    vendor TEXT NOT NULL,
    support_end_date TEXT,
    status TEXT NOT NULL
);

-- 3. Application-Technology relationship table
CREATE TABLE IF NOT EXISTS app_technologies (
    app_id TEXT NOT NULL REFERENCES applications(id) ON DELETE CASCADE,
    tech_id TEXT NOT NULL REFERENCES technologies(id) ON DELETE CASCADE,
    PRIMARY KEY (app_id, tech_id)
);

-- 4. Dependencies table: source_app_id DEPENDS ON target_app_id
CREATE TABLE IF NOT EXISTS dependencies (
    source_app_id TEXT NOT NULL REFERENCES applications(id) ON DELETE CASCADE,
    target_app_id TEXT NOT NULL REFERENCES applications(id) ON DELETE CASCADE,
    dependency_type TEXT NOT NULL,
    data_classification TEXT NOT NULL,
    PRIMARY KEY (source_app_id, target_app_id, dependency_type)
);

-- 5. Audit Log table
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    role TEXT NOT NULL,
    question TEXT NOT NULL,
    route TEXT NOT NULL,
    tools_called TEXT NOT NULL,
    generated_sql TEXT,
    evidence_ids TEXT,
    answer_text TEXT NOT NULL,
    refusal_flag BOOLEAN NOT NULL DEFAULT 0,
    latency_ms REAL NOT NULL,
    model_name TEXT NOT NULL
);

-- Indexes for performance
CREATE INDEX IF NOT EXISTS idx_apps_unit ON applications(business_unit);
CREATE INDEX IF NOT EXISTS idx_apps_lifecycle ON applications(lifecycle_status);
CREATE INDEX IF NOT EXISTS idx_apps_crit ON applications(criticality);
CREATE INDEX IF NOT EXISTS idx_dep_source ON dependencies(source_app_id);
CREATE INDEX IF NOT EXISTS idx_dep_target ON dependencies(target_app_id);
CREATE INDEX IF NOT EXISTS idx_tech_support ON technologies(support_end_date);
CREATE INDEX IF NOT EXISTS idx_audit_timestamp ON audit_log(timestamp);

-- Role-Based Views:
-- Analyst: owner_email is masked to '[REDACTED]'
CREATE VIEW IF NOT EXISTS v_applications_analyst AS
SELECT
    id, name, business_unit, owner_name,
    '[REDACTED]' AS owner_email,
    tech_owner, hosting, criticality, lifecycle_status, go_live_date, end_of_life_date, description
FROM applications;

-- Viewer: owner_email, owner_name, and criticality are masked to '[REDACTED]'
CREATE VIEW IF NOT EXISTS v_applications_viewer AS
SELECT
    id, name, business_unit,
    '[REDACTED]' AS owner_name,
    '[REDACTED]' AS owner_email,
    tech_owner, hosting,
    '[REDACTED]' AS criticality,
    lifecycle_status, go_live_date, end_of_life_date, description
FROM applications;
"""

TABLE_DESCRIPTIONS = """
Database Schema (as of reference date: {as_of_date}):

1. Table: applications
   - id (TEXT, PK): Unique identifier, e.g. 'APP-001'
   - name (TEXT): Application name, e.g. 'Retail Online Banking'
   - business_unit (TEXT): One of Retail Banking, Corporate Banking, Markets, Risk, Finance, Compliance, Technology Operations, Wealth
   - owner_name (TEXT): Business owner full name
   - owner_email (TEXT): Business owner internal email
   - tech_owner (TEXT): Engineering team / tech lead
   - hosting (TEXT): on_prem, private_cloud, public_cloud
   - criticality (TEXT): Tier 1 (mission critical), Tier 2, Tier 3, Tier 4
   - lifecycle_status (TEXT): Adopt, Hold, Retire, End-of-Life
   - go_live_date (TEXT): ISO date YYYY-MM-DD
   - end_of_life_date (TEXT): ISO date YYYY-MM-DD
   - description (TEXT): Overview of application capabilities (no owner info)

2. Table: technologies
   - id (TEXT, PK): Unique identifier, e.g. 'TECH-001'
   - name (TEXT): Technology name, e.g. 'Java 11', 'Oracle 12c', 'Python 3.8'
   - category (TEXT): Language, Database, Framework, Middleware, Operating System
   - version (TEXT): Version string
   - vendor (TEXT): Technology vendor, e.g. 'Oracle', 'Apache', 'Microsoft'
   - support_end_date (TEXT): ISO date YYYY-MM-DD when vendor support ends
   - status (TEXT): Approved, Deprecated, Prohibited

3. Table: app_technologies
   - app_id (TEXT, FK -> applications.id)
   - tech_id (TEXT, FK -> technologies.id)
   - PRIMARY KEY (app_id, tech_id)

4. Table: dependencies
   - source_app_id (TEXT, FK -> applications.id): The application that DEPENDS on target_app_id
   - target_app_id (TEXT, FK -> applications.id): The application being depended upon
   - dependency_type (TEXT): api, database, messaging, batch_file
   - data_classification (TEXT): Public, Internal, Confidential, Restricted
   - Note: source_app_id DEPENDS ON target_app_id. If target_app_id fails, source_app_id is impacted.
"""


def init_db(db_path: Optional[Path] = None) -> None:
    """Initialize database tables and views."""
    target_path = db_path or settings.get_db_path()
    target_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(target_path)
    try:
        conn.executescript(SCHEMA_SQL)
        conn.commit()
    finally:
        conn.close()


def get_connection(read_only: bool = True, db_path: Optional[Path] = None) -> sqlite3.Connection:
    """Get a database connection, defaulting to read-only mode."""
    target_path = db_path or settings.get_db_path()
    if read_only:
        uri = f"file:{target_path.resolve()}?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=10.0)
    else:
        conn = sqlite3.connect(target_path, timeout=10.0)
    conn.row_factory = sqlite3.Row
    return conn


def get_schema_for_prompt() -> str:
    """Return formatted schema description for SQL generation prompts."""
    return TABLE_DESCRIPTIONS.format(as_of_date=settings.as_of_date)

