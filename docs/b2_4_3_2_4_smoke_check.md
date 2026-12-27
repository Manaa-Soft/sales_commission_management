# B2.4.3.2.4 — Snapshot History Pagination Desk UI Smoke Checks

**Status:** Pending manual verification (no browser session available in agent environment)
**Report:** Performance Achievement Snapshot History
**Commit (R9-B code fix):** `e0e3527253ed2bc98cce3394320118f688b18b40`
**Branch:** `feature/enterprise-spm-modular-monolith`
**Date:** 2026-12-27

## Preconditions
- Frappe Desk access to the site running this branch.
- User has access to the `Performance Achievement Snapshot History` report.
- Dataset has enough Snapshot records to produce at least 2 pages (set Page Size smaller than total records, e.g. 1 or 2).
- At least one filter (company/target/owner/status/date) has values that can be changed.

## Smoke Checks

Record for each check: **Pass / Fail**, tester, timestamp, screenshot or short note.

| # | Check | Steps | Expected | Result | Evidence |
|---|-------|-------|----------|--------|----------|
| 1 | Previous disabled at offset 0; works from later page | Open report, set Page Size small (e.g. 1), run report. Observe Previous at offset 0. Click Next to go to later page. Click Previous. | At offset 0, Previous is disabled (not clickable). On a later page, Previous is enabled and returns to previous page (offset decreases by limit). |  |  |
| 2 | Next enabled on truncated page; disabled on final page | On a truncated page (more records exist), observe Next. Navigate forward until final page (no more records). | Next is enabled when page is truncated (more records available). Next is disabled on final/non-truncated page and does not advance into empty results. |  |  |
| 3 | Filter change resets offset to 0 | Navigate to a later page (offset > 0). Change a non-pagination filter (company/target/owner/status/date) and refresh/run. | Offset resets to 0 (first page) after filter change. |  |  |
| 4 | Page Size change resets offset to 0 | Navigate to a later page (offset > 0). Change Page Size (limit) and refresh/run. | Offset resets to 0 (first page) after page size change. |  |  |

## Notes to Capture
- Browser and Desk version used.
- Page Size and total record count used during test.
- Whether truncation indicator ("Truncated") appeared when expected.
- Any console errors observed.

## Acceptance Gate
B2.4.3.2.4 can be formally accepted only after all 4 checks pass and evidence is recorded. B2.4.4.1 remains unauthorized until that acceptance.
