# Partner contributor compensation policy

Status: decided (2026-12-15). Applies to Commission Plan contributors of type
Sales Partner (`Commission Contributor` rows).

## Decision

1. **v7 is authoritative for new processing.** A Sales Partner contributor in a
   v7 item-level attribution earns `item_commission * split share`, exactly like
   a Sales Person contributor. `item_commission` is the Commission Rule / slab
   result. The contributor's `commission_rate` is informational under the
   pool-distribution model, as documented on the field itself.
2. **Legacy behavior is frozen, not rewritten.** The pre-v7 path's
   `basis * partner rate * split` branch stays as-is for documents already
   governed by legacy snapshots. Changing it would silently restate historical
   commission amounts.
3. **Historical entries are never recalculated with the v7 model.** Submitted
   Commission Entries, their snapshots and their reversals keep their original
   meaning. A model change applies only to documents processed after it.
4. **No duplicate partner compensation in v7.** When the same Sales Partner is
   both a plan contributor and the invoice-level external partner, the plan
   contributor component is the only one frozen: `resolve_item_components`
   suppresses the independent external component. The legacy/DN paths apply the
   same rule through `plan_partner_beneficiaries`.

## Evidence

- `tests/test_item_attribution.py::TestPlanContributorV7Execution` - mixed
  contributors earn 60/40, beneficiary-type gating in both directions, and a
  partner-header plan component still executes its contributor.
- `tests/test_item_attribution.py::TestItemAttributionSnapshotV7::test_external_partner_component_not_duplicated_for_plan_partner`
  - the external component is suppressed for the same partner and kept for a
  different one.
- `tests/test_dn_per_item.py::TestProcessDeliveryNoteRouting::test_partner_plan_contributor_earns_in_legacy_dn_path`
  - the DN path pays the contributor once, not the external pool as well.

## Consequence

A partner whose contractual compensation depends on its Sales Partner
commission rate must not be configured as a Plan Contributor under the v7 pool
model; that rate is not applied there. This is intentional and documented
rather than an implicit difference between paths.
