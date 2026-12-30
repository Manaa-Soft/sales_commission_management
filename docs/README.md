# Documentation index

Two kinds of documents live here. **Reference** docs describe how the app works now and are kept current. **Records** are point-in-time evidence (audits, reviews, runbooks, phase designs) and are kept as written, because rewriting them would falsify history.

Consolidation note: the former standalone reference/record documents listed below (Enterprise SPM roadmap, access matrix, baseline, module inventory, single-ledger audit, monetary precision, partner-contributor compensation, quantity normalization, sales-performance incentive plan, Phase 0 diagnostics, Phase 0 baseline audit, Phase 3 payout lifecycle design, Round 15 audit, P0 fix plan, stage 2 ledger status, runbook, gross-profit compat review, semgrep dispositions, and the B2.x discovery/plan/smoke-check set) were merged verbatim into the canonical reference documents they relate to (`architecture.md`, `api.md`, `calculation.md`, `installation.md`, `contributing.md`, `testing.md`, `change.md`) under `## Migrated from ...` sections. Their original files were removed. Search those target documents for the original filename to locate the migrated content.

## Reference

| Document | Content |
|---|---|
| [Architecture](architecture.md) | Module layout, commission data flow, incentive stage table, key decisions, Enterprise SPM roadmap/module inventory/access matrix/baseline/single-ledger audit, sales-performance incentive plan, and Phase 0 diagnostics (consolidated) |
| [DocTypes](doctypes.md) | Field-level reference for every DocType |
| [Commission Calculation](calculation.md) | Commission formulas, reversal, payment allocation, incentive formulas, monetary precision, quantity normalization, Phase 3 payout lifecycle, gross-profit compatibility (consolidated) |
| [API Reference](api.md) | Whitelisted endpoints and server-side engine entry points, API lifecycle contract, permission enforcement (consolidated) |
| [Hooks and Events](hooks.md) | Every `doc_events` and scheduler registration |
| [Installation and Setup](installation.md) | Install, configure, cutovers, legacy frozen snapshot backfill runbook (consolidated) |
| [Testing](testing.md) | How to run and write tests, snapshot history pagination smoke checks (consolidated) |
| [Contributing](contributing.md) | Workflow, conventions, guardrails, semgrep dispositions (consolidated) |
| [Change Log](change.md) | What changed, by module; consolidated B2.x discovery/plans/audits and SPM baseline/fix plans (consolidated) |
| [Update Log](UPDATE_LOG.md) | Chronological session log |
| [Architecture Decision Records](adr/README.md) | Phase 1 decisions: modular monolith, domain boundaries, target model, credit policy, incentive integration, period governance, versioning, Phase 0 decisions |

## Records (kept as written)

| Document | Content |
|---|---|
| [Target Decoupling Phase 1](commission-target-decoupling-phase1.md) | First phase of target decoupling |
| [Design: Pending Cost Commission](design/pending-cost-commission.md) | Design for commissions on pending cost |
| [Superpowers plans and specs](superpowers/) | Plan-versioning, item-attribution, delivery-note and period-reconciliation plans and designs |