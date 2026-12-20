# Documentation index

Two kinds of documents live here. **Reference** docs describe how the app works now and are kept current. **Records** are point-in-time evidence (audits, reviews, runbooks, phase designs) and are kept as written, because rewriting them would falsify history.

## Reference

| Document | Content |
|---|---|
| [Architecture](architecture.md) | Module layout, commission data flow, incentive stage table, key decisions |
| [Enterprise SPM Implementation Roadmap](enterprise-spm-implementation-plan.md) | Step-by-step AI coding-agent plan, phases, deliverables, migrations, test gates and release criteria |
| [DocTypes](doctypes.md) | Field-level reference for every DocType |
| [Commission Calculation](calculation.md) | Commission formulas, reversal, payment allocation, incentive formulas |
| [API Reference](api.md) | Whitelisted endpoints and server-side engine entry points |
| [Hooks and Events](hooks.md) | Every `doc_events` and scheduler registration |
| [Installation and Setup](installation.md) | Install, configure, cutovers |
| [Testing](testing.md) | How to run and write tests |
| [Contributing](contributing.md) | Workflow, conventions, guardrails |
| [Monetary Precision](monetary-precision.md) | The one site-wide accounting precision policy |
| [Partner Contributor Compensation](partner-contributor-compensation-policy.md) | Decided policy for Sales Partner contributors |
| [Quantity Normalization](quantity-normalization.md) | Target UOM normalization and its limits |
| [Sales Performance and Incentive Architecture Plan](plan-sales-performance-incentive.md) | The seven-stage incentive plan and its contracts |
| [Architecture Decision Records](adr/README.md) | Phase 1 decisions: modular monolith, domain boundaries, target model, credit policy, incentive integration, period governance, versioning, Phase 0 decisions |
| [Phase 0: Diagnostics and Navigation](phase0-diagnostics-and-navigation.md) | What Phase 0 changed, what was verified locally, and the bench gates still to run |
| [Module Mapping Inventory](enterprise-spm-module-inventory.md) | Phase 2 plan: every asset's current and proposed module, decision, risk, migration order and rollback |
| [Single-Ledger Compatibility Audit](enterprise-spm-single-ledger-audit.md) | Field-by-field mapping of the existing target progress ledger to the Performance Target contract, with the reuse decision and the six additive fields |
| [Access Matrix](enterprise-spm-access-matrix.md) | Phase 3: roles, who may see or act on each record, how each rule is enforced today, and the remaining gaps |
| [Enterprise SPM Baseline (Phase 0)](enterprise-spm-baseline.md) | Accepted baseline: source tree hash, environment, inventory, suite and static analysis, workflow snapshots |
| [Change Log](change.md) | What changed, by module |
| [Update Log](UPDATE_LOG.md) | Chronological session log |

## Records (kept as written)

| Document | Content |
|---|---|
| [Phase 0 Baseline Audit](phase0-baseline-audit.md) | Audit of the payout lifecycle baseline |
| [Phase 3 Payout Lifecycle Design](phase3-payout-lifecycle-design.md) | Payout, recovery and GL design |
| [Round 15 Audit Review](ROUND15_AUDIT_REVIEW.md) | Review round 15 |
| [P0 Remaining Fix Plan](P0_REMAINING_FIX_PLAN.md) | Remaining fixes at the time of writing |
| [Stage 2 Target Progress Ledger Status](stage2-target-progress-ledger-status.md) | Status of the target progress ledger |
| [Target Decoupling Phase 1](commission-target-decoupling-phase1.md) | First phase of target decoupling |
| [Runbook: Legacy Frozen Snapshot Backfill](runbook-legacy-frozen-snapshot-backfill.md) | Operational runbook |
| [Review: ERPNext Gross Profit Compatibility](review-erpnext-gross-profit-compat.md) | Compatibility review |
| [Semgrep Dispositions](semgrep-dispositions.md) | Accepted and rejected semgrep findings |
| [Design: Pending Cost Commission](design/pending-cost-commission.md) | Design for commissions on pending cost |
| [Superpowers plans and specs](superpowers/) | Plan-versioning, item-attribution, delivery-note and period-reconciliation plans and designs |
