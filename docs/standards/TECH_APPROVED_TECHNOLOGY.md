# Approved Technologies and Technical Stack Baseline

Document ID: STD-TEC-007  
Version: 5.0  
Effective Date: 2024-07-01  
Review Date: 2026-11-15  

## Section 1: Programming Languages and Runtimes

### Clause TECH-1.1: Approved Language Baselines
The enterprise approved programming languages for active production development are Java 17+, Python 3.10+, Go 1.21+, and TypeScript 5.0+. All new software initiatives must adopt approved versions.

### Clause TECH-1.2: Deprecated Runtimes
Java 8 and Java 11 are officially Deprecated. Python 3.8 and Python 3.9 are Deprecated. Existing applications utilizing these runtimes must submit an upgrade plan to migrate to supported LTS releases before their target end-of-life date.

## Section 2: Database and Operating System Standards

### Clause TECH-1.3: Relational Database Standards
Approved relational database engines are PostgreSQL 14+ and Oracle 19c+. Oracle 12c is classified as Prohibited due to vendor end-of-support status. Any application currently connected to Oracle 12c must execute an emergency migration to PostgreSQL or Oracle 19c.

### Clause TECH-1.4: Operating System Lifecycle Policy
Windows Server 2012 and CentOS 7 are classified as Prohibited across all on_prem and cloud environments. Production servers must run Rocky Linux 9, Red Hat Enterprise Linux 9, or Windows Server 2022.

