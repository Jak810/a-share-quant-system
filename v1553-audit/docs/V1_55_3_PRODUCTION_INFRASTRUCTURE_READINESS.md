# V1.55.3 Production Infrastructure Readiness — G-013 to G-016

Status: **design and repository-side readiness specification only**. No production cloud account, mainland-China VPC, KMS/HSM, managed database, broker circuit, monitoring tenant, or disaster-recovery site has been provisioned or independently accepted by this change. The PAPER implementation remains single-host SQLite.

## Non-negotiable deployment boundary

- Development, integration test, paper/shadow, and production are separate environments with separate accounts/projects, networks, databases, identities, secrets, encryption keys, and data access policies.
- The production trading service and authorized market/broker connectivity are intended to run in mainland China. Region selection, cross-border data flows, data residency, cybersecurity, financial-sector and exchange obligations must be confirmed by qualified legal/compliance and the relevant vendors before provisioning. This document is not a legal opinion.
- Development may use a low-cost cloud environment. Production must not inherit development credentials, databases, test fixtures, signing keys, or network routes.
- No production deployment, live order path, or production account unlock is authorized by this specification.

## G-013 — Production identity, secrets, and cryptographic trust

| Control | Required implementation/evidence | Current status |
|---|---|---|
| Workload identity | Separate service identities for order gateway, risk, execution ingestion, reconciliation, research, and operations; short-lived workload credentials | Not provisioned |
| Human identity | MFA, role-based access, least privilege, joiner/mover/leaver process, privileged session audit | Not provisioned |
| Dual control | Two independently authenticated approvers; distinct people and roles; no shared accounts; approval bound to exact environment/account/order/evidence/quantity/expiry | Contract defined; identity provider absent |
| KMS/HSM | Non-exportable asymmetric signing keys, key ownership, rotation, revocation, backup/recovery and audit; production key IDs pinned by policy | Not provisioned |
| Broker trust roots | Broker-native certificates/public keys, source identity-to-account mapping, certificate validity/revocation and protocol conformance | Not supplied |
| Secret delivery | Managed secret vault; no secrets in Git, images, logs, mobile clients or CI artifacts; rotation drills | Not provisioned |
| Research isolation | Research agents and candidate algorithms cannot access broker credentials, production signing keys, order submission, or production database | Policy required; production IAM absent |

Acceptance evidence: architecture and threat model; identity-provider configuration; KMS/HSM key ceremony and rotation/revocation drill; signed authorization test vectors; source-to-account allowlist; privileged-access review; independent penetration and security review. A boolean configuration flag or caller-supplied signature string is not evidence.

## G-014 — Production database, high availability, backup and disaster recovery

The current SQLite stores are single-host PAPER/reference adapters. They do not provide multi-host fencing or production failover guarantees.

Required production design:
1. Move the authoritative order, execution, cash, positions/lots, fee, reservation, budget and lifecycle-event ledgers into one supported transactional database cluster so each fill/reconciliation decision commits atomically.
2. Use a supported HA topology with documented primary election, quorum, split-brain prevention, connection fencing and tested failover. Every writer must carry a monotonically increasing fencing epoch; stale leaders must be rejected by the database, not merely by an application-side lease timer.
3. Enforce unique constraints for (account, source, broker_execution_id), (account, source, source_sequence), (account, source, nonce) and fill IDs. Preserve immutable append-only evidence and audit events.
4. Store raw broker evidence in a separately governed encrypted immutable archive with retention lock, content digest, retrieval verification and legal hold.
5. Produce encrypted, offsite backups with independent credentials and immutable retention. Document point-in-time recovery, key recovery, restore ordering and reconciliation after restore.
6. Define RPO/RTO with the business owner and broker/market-data service limits. Do not invent targets; record approved numeric targets before production approval.
7. Conduct scheduled restore, regional-loss, primary-failure, stale-writer and corruption drills. A successful backup job is not a successful recovery drill.

Acceptance evidence: database vendor/topology decision; consistency and fencing design; failure-injection results; signed RPO/RTO approval; restore and failover reports; independently reconciled post-restore account ledgers.

## G-015 — Production monitoring, operations and incident response

Required service telemetry:
- order lifecycle transitions and age by state (UNKNOWN, CANCEL_PENDING, PARTIALLY_FILLED, terminal); broker acknowledgement and cancel latency;
- execution source sequence gaps, duplicate IDs/nonces, signature failures, quarantine volume and reconciliation lag;
- cash, positions/lots, fees, fills, reservations and every budget-tier invariants;
- risk denials, account locks, emergency stops, stale data, market-data source health, strategy/portfolio exposure and concentration limits;
- database availability, replication lag, transaction conflicts, connection pool, backup freshness, archive integrity and storage capacity;
- deployment version, policy version, key ID (never key material), access changes, approval and audit-event integrity.

Required operational controls:
- centralized structured logs with sensitive-data redaction and immutable security audit retention;
- metrics/traces with service ownership, dashboards, alert routing and escalation;
- severity-based runbooks for broker disconnect, unknown order, sequence gap, evidence mismatch, risk lock, database failover, stale leader, key compromise, market-data outage and rollback;
- 24/7 coverage model appropriate to the approved trading schedule, named on-call ownership, incident commander and broker/vendor escalation contacts;
- controlled release, canary/shadow, rollback and post-incident review; no automated unlock after a reconciliation/security alert.

Acceptance evidence: alert-to-human exercises, incident simulations, on-call roster, runbook sign-off, monitoring coverage report, audit retention and rollback drill.

## G-016 — Mainland China deployment and environment separation

Target topology (to be finalized with approved providers and compliance):
- production order/risk/execution services in an approved mainland-China region;
- private subnets and private service endpoints; strict egress allowlists for broker, exchange-authorized data vendors, time synchronization, KMS and observability;
- separate production VPC/project/account and separate development/test tenancy;
- private connectivity to broker gateways where supported; no public admin ports;
- approved domestic market-data sources and documented vendor licenses/redistribution rights; explicit source freshness and fallback policy;
- encrypted data at rest and in transit, controlled cross-region backup and explicit review of any cross-border personal, account or transaction data;
- production secrets and signing operations remain inside approved production security boundaries; CI receives no production secrets;
- time synchronization, timezone handling, exchange calendars and trading-session controls verified against authoritative sources.

Acceptance evidence: approved region/provider and data-flow assessment; network segmentation test; broker/vendor connectivity certification; deployment rehearsal; security baseline scan; production-like shadow run; rollback and disaster-recovery drill; compliance and independent operations sign-off.

## Release gates and prohibited shortcuts

| Gate | Must be true before production approval |
|---|---|
| Identity and keys | G-013 evidence complete, independent review passed |
| Database and DR | G-014 HA/fencing/restore drills passed against production topology |
| Operations | G-015 alerts, runbooks, on-call and incident drills accepted |
| Mainland deployment | G-016 region, connectivity, data rights and compliance accepted |
| Trading authorization | Separate account-level approval, risk-policy approval and broker certification |
| Final acceptance | Independent end-to-end review, shadow run and signed go/no-go |

Do not substitute SQLite WAL, local process locks, CI success, a green dashboard, a test signature, a manually populated readiness field, or a successful wheel build for any of these controls. No release gate in this document is marked complete.

## Repository implementation boundary

This release may continue to improve contracts, tests, deployment manifests and runbooks. Provisioning a cloud account, creating KMS keys, selecting a database provider, setting legal data residency, establishing broker connectivity and running production acceptance require owner/vendor/legal/security decisions and external access. Until then, production remains blocked by design.
