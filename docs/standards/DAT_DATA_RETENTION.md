# Data Classification and Retention Policy

Document ID: STD-DAT-005  
Version: 3.1  
Effective Date: 2024-02-01  
Review Date: 2026-11-15  

## Section 1: Data Classification Framework

### Clause DAT-1.1: Classification Categories
All enterprise data assets and dependencies must be tagged with one of four data classification tiers:
- Public: Information intended for general public release.
- Internal: Standard business data restricted to internal workforce members.
- Confidential: Commercially sensitive business, financial, or partner information.
- Restricted: Highly sensitive data including customer PII, payment card data (PCI), and regulatory reporting secrets.

### Clause DAT-1.2: Encryption Mandates for Restricted Data
Any application dependency transmitting data classified as Restricted must enforce encryption in transit using TLS 1.3 or higher. Unencrypted transmission of Restricted data is a critical security non-compliance.

## Section 2: Retention Periods and Disposal

### Clause DAT-2.1: Financial and Audit Record Retention
Financial transaction records, audit logs, and general ledger postings must be retained for exactly 7 years from the date of generation to comply with international banking regulations.

### Clause DAT-2.2: Decommissioning Sanitization
Prior to marking an application as End-of-Life, all persistent data stores must undergo certified cryptographic erasure in compliance with NIST SP 800-88 Rev 1 guidelines.

