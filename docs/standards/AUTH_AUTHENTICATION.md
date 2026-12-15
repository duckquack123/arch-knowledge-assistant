# Authentication and Access Control Standard

Document ID: STD-SEC-001  
Version: 3.2  
Effective Date: 2024-01-15  
Review Date: 2026-11-15  

## Section 1: User Authentication

### Clause AUTH-1.1: Multi-Factor Authentication
Multi-Factor Authentication (MFA) is strictly mandatory for all public-facing applications and all internal Tier 1 (mission-critical) systems. Single-factor username/password access to these systems is prohibited.

### Clause AUTH-1.2: Identity Federation and Single Sign-On
All internal enterprise web applications must federate with the Enterprise Identity Provider using OpenID Connect (OIDC) or SAML 2.0. Applications must not manage independent credential stores or local user password hashes.

## Section 2: Service and API Authentication

### Clause AUTH-2.1: Machine-to-Machine Security
All inter-application service-to-service communications between Tier 1 applications must enforce mutual Transport Layer Security (mTLS) with short-lived X.509 certificates and OAuth 2.0 client credentials.

### Clause AUTH-2.2: Credential Lifecycle and Rotation
API keys, service account tokens, and encryption keys must be rotated at a minimum frequency of every 90 days. Systems must support zero-downtime key rotation.

## Section 3: Prohibited Authentication Practices

### Clause AUTH-3.1: Prohibited Mechanisms
Plaintext HTTP Basic Authentication, shared interactive service accounts, and hardcoded static credentials are explicitly prohibited across all enterprise environments.

### Clause AUTH-3.2: Secret Management
Application code repositories, build artifacts, and configuration files must not contain unencrypted secrets or credentials. All secrets must be dynamically fetched from the enterprise vault service at runtime.

