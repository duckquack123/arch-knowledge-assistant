# Third-Party and Vendor Risk Management Policy

Document ID: STD-VEN-008  
Version: 2.0  
Effective Date: 2024-08-15  
Review Date: 2026-11-15  

## Section 1: Vendor Assurance

### Clause SEC-1.1: Annual Third-Party Compliance Audits
All third-party Software-as-a-Service (SaaS) and managed service providers hosting or processing enterprise workloads must provide an active SOC 2 Type II or ISO/IEC 27001 certification annually.

### Clause SEC-1.2: Vulnerability Remediation SLAs
Third-party libraries, container base images, and commercial off-the-shelf software packages with known Common Vulnerabilities and Exposures (CVEs) scored Critical (CVSS >= 9.0) must be patched within 14 days of publication.

## Section 2: External Integration Topologies

### Clause SEC-1.3: Gateway Isolation for Third-Party Interfaces
Direct external database connections or unprotected socket links to third-party vendor platforms are strictly prohibited. All external inbound and outbound traffic must route through the enterprise API Gateway and DMZ egress proxies.

