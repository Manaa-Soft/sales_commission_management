# B2.4.3.2.4 - Snapshot History Pagination Desk UI Smoke Checks

**Status:** Pending (partial evidence captured; not accepted for formal sign-off)
**Report:** Performance Achievement Snapshot History
**Commit (R9-B code fix):** `e0e3527253ed2bc98cce3394320118f688b18b40`
**Branch:** `feature/enterprise-spm-modular-monolith`
**Date:** 2026-12-27
**Evidence captured:** 2026-12-28 02:37 (Windows taskbar, as reported) / Tester: MM (sidebar avatar, as reported) / Browser: Google Chrome (desktop)

## Preconditions
- Frappe Desk access to the site running this branch.
- User has access to the `Performance Achievement Snapshot History` report.
- Dataset has enough Snapshot records to produce at least 2 pages (set Page Size smaller than total records, e.g. 1 or 2).
- At least one filter (company/target/owner/status/date) has values that can be changed.

## Smoke Checks

Record for each check: **Pass / Fail**, tester, timestamp, screenshot or short note.

| # | Check | Steps | Expected | Result | Evidence |
|---|-------|-------|----------|--------|----------|
| 1 | Previous disabled at offset 0; works from later page | Open report, set Page Size small (e.g. 1), run report. Observe Previous at offset 0. Click Next to go to later page. Click Previous. | At offset 0, Previous is disabled (not clickable). On a later page, Previous is enabled and returns to previous page (offset decreases by limit). | UNVERIFIED / PARTIAL | `image_36931e.webp` (offset 0, PAS-2026-0187), `image_36931c.webp` (offset 1, PAS-2026-0186), `image_36931b.webp` (offset 2, PAS-2026-0154). Offset advances `0 -> 1 -> 2` with distinct snapshots and `Truncated: true` shown, but Pagination dropdown is collapsed in all images so Previous control state is not visible. |
| 2 | Next enabled on truncated page; disabled on final page | On a truncated page (more records exist), observe Next. Navigate forward until final page (no more records). | Next is enabled when page is truncated (more records available). Next is disabled on final/non-truncated page and does not advance into empty results. | UNVERIFIED / PARTIAL | `image_36931e.webp`, `image_36931c.webp`, `image_36931b.webp` all show `Truncated: true` and offsets advance (implies Next worked), but Next button state and final-page disabled state are not captured; no final-page screenshot. |
| 3 | Filter change resets offset to 0 | Navigate to a later page (offset > 0). Change a non-pagination filter (company/target/owner/status/date) and refresh/run. | Offset resets to 0 (first page) after filter change. | NOT RUN / NOT CAPTURED | No filter change shown; Company/Performance Target/Target Owner/Status/From Date/To Date are empty across all three captures. No before/after evidence. |
| 4 | Page Size change resets offset to 0 | Navigate to a later page (offset > 0). Change Page Size (limit) and refresh/run. | Offset resets to 0 (first page) after page size change. | NOT RUN / NOT CAPTURED | No Page Size (`limit`) change shown; URL stays `limit=1` across all three captures. No before/after evidence. |

## Screenshot-to-Check Mapping

- **`image_36931e.webp`:** Baseline / Check 1 start & Check 2 truncation view (`?limit=1`, offset `0`, `PAS-2026-0187`, `Truncated: true`)
- **`image_36931c.webp`:** Check 1 progression & Check 2 truncation view (`?limit=1&offset=1`, offset `1`, `PAS-2026-0186`, `Truncated: true`)
- **`image_36931b.webp`:** Check 1 progression & Check 2 truncation view (`?limit=1&offset=2`, offset `2`, `PAS-2026-0154`, `Truncated: true`)

## Notes to Capture
- Browser and Desk version used: Google Chrome (desktop); version not captured.
- Page Size and total record count used during test: Page Size `1`; total record count not captured.
- Whether truncation indicator ("Truncated") appeared when expected: Present (`Truncated: true`) on all three captures.
- Any console errors observed: not captured.

## What to Capture Next for Sign-Off

1. Open the **Pagination** menu at `offset=0` and at `offset>=1` so `Previous` and `Next` disabled/enabled states are visible.
2. Capture the **final page** showing `Truncated: false` (or `Next` disabled).
3. Capture **before/after** states after changing a filter (e.g., `Status` or `Company`) and after changing **Page Size** (`limit`), confirming the URL/offset resets to `0`.

## Acceptance Gate
B2.4.3.2.4 can be formally accepted only after all 4 checks pass and evidence is recorded. B2.4.4.1 remains unauthorized until that acceptance.
