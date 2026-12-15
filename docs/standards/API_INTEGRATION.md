# Enterprise API and Integration Standards

Document ID: STD-INT-003  
Version: 2.5  
Effective Date: 2024-03-10  
Review Date: 2026-11-15  

## Section 1: Synchronous API Standards

### Clause API-1.1: OpenAPI Specification Mandate
All RESTful APIs exposed by enterprise applications must maintain a complete OpenAPI 3.0+ specification published to the Enterprise API Catalog. Undocumented private endpoints are prohibited.

### Clause API-1.2: Latency and Resiliency Controls
Synchronous service-to-service calls must configure connection timeouts not exceeding 1000ms and execution timeouts not exceeding 3000ms. All client applications calling Tier 1 APIs must implement circuit breakers.

## Section 2: Integration Mechanisms

### Clause API-2.1: Deprecation of Batch File Transfers
Batch file transfers between applications (such as SFTP CSV/XML drops) are deprecated across all business units. New integrations must utilize REST APIs or event streaming. Existing batch file dependencies must be retired by 2027-12-31.

### Clause API-2.2: Asynchronous Event Streaming
Cross-domain asynchronous integration must use Apache Kafka. Event schemas must be registered in the enterprise schema registry and adhere to backward compatibility standards. Direct database-to-database shared table links are prohibited.

