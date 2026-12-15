# Cloud Hosting and Infrastructure Architecture Standard

Document ID: STD-CLD-004  
Version: 3.0  
Effective Date: 2024-05-20  
Review Date: 2026-11-15  

## Section 1: Hosting Environments

### Clause CLD-1.1: High Availability for Public Cloud Workloads
Tier 1 applications deployed in public_cloud environments must be architected for multi-region resilience with active-active or active-standby automated failover. Recovery Point Objective (RPO) must be under 5 minutes and Recovery Time Objective (RTO) must be under 15 minutes.

### Clause CLD-1.2: Cloud Migration Restrictions for Legacy Systems
On-premise (on_prem) applications that are designated in Retire or End-of-Life lifecycle status are prohibited from migrating to public_cloud or private_cloud environments. Legacy systems must be decommissioned in place.

## Section 2: Containerization and Database Infrastructure

### Clause CLD-2.1: Container Orchestration Guidelines
All microservice workloads hosted in private or public clouds must run on enterprise Kubernetes clusters with explicit CPU and memory resource requests and limits configured.

### Clause CLD-2.2: Automated Cloud Database Backups
Relational and document databases running in cloud environments must maintain point-in-time recovery (PITR) with automated continuous backup snapshots retained for a minimum of 35 days.

