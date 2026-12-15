# Technology and Application Lifecycle Management Policy

Document ID: STD-LIF-002  
Version: 4.0  
Effective Date: 2024-06-01  
Review Date: 2026-11-15  

## Section 1: Lifecycle Stages

### Clause EOL-1.1: Standard Lifecycle Taxonomy
All applications and technologies registered in the enterprise repository must be assigned exactly one lifecycle status:
- Adopt: Approved for active development, enhancements, and new deployments.
- Hold: Maintained for existing capabilities only; no new features or new architectural dependencies permitted.
- Retire: Scheduled for decommissioning; actively migrating existing users and integrations to target systems.
- End-of-Life: Formal operational termination; systems must be isolated, read-only, or decommissioned.

### Clause EOL-1.2: Restrictions on Applications in Hold Status
Applications designated in Hold status must not take on new upstream or downstream dependencies. New integrations targeting Hold applications must be rejected by the Architecture Review Board.

### Clause EOL-1.3: Decommissioning Timeline for Retire Systems
Applications moved to Retire status must complete full system decommissioning within 12 months. All dependent systems must transition their interfaces to designated successor systems before the application end-of-life date.

### Clause EOL-1.4: Unsupported Technology Exceptions
Technologies that have reached their vendor support end date (support_end_date prior to the reference date) must not be utilized by Tier 1 or Tier 2 applications unless an approved Architecture Board exception is on file. Any Tier 1 or Tier 2 application using unsupported technologies without an approved exception constitutes a Critical Architecture Violation requiring remediation within 90 days.

### Clause EOL-1.5: End-of-Life Interface Termination
Applications that reach End-of-Life status must immediately sever all external batch file transfers, API endpoints, and message queues. No live inbound connections are permitted to End-of-Life systems.

