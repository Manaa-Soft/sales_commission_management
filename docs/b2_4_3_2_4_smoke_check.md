# B2.4.3.2.4 - Snapshot History Pagination Desk UI Smoke Checks

**Status:** All 4 checks PASS (automated via Playwright browser automation)
**Report:** Performance Achievement Snapshot History
**Commit (R9-B code fix):** `e0e3527253ed2bc98cce3394320118f688b18b40`
**Branch:** `feature/enterprise-spm-modular-monolith`
**Date:** 2026-12-27
**Evidence captured:** 2026-12-28 (automated via Playwright browser automation, Chromium headless)
**Tester:** Automated (Playwright)
**Browser:** Chromium (headless, via Playwright 1.66.1)
**Dataset:** 36 Snapshot records total in database; 14 visible in report query (authorized Performance Targets). Page Size 1 (limit=1) for checks 1-3, changed to 2 for check 4.

## Record Count Clarification

The database contains 36 `Performance Achievement Snapshot` records total. However, the report query returns 14 records because it is filtered to authorized Performance Targets (Administrator path retrieves all Performance Target names, but only 14 snapshots reference those targets). The pagination operates on the 14 report-visible records, not the 36 total database records.

- **Total stored records:** 36
- **Report-visible records (authorized):** 14
- **Pages at limit=1:** 14 (offsets 0-13)
- **Final page reached after:** 13 Next clicks (offset 13 = 14th page)

## Preconditions
- Frappe Desk access to the site running this branch. (Met)
- User has access to the `Performance Achievement Snapshot History` report. (Met - Administrator)
- Dataset has enough Snapshot records to produce at least 2 pages. (Met - 14 report-visible records)
- At least one filter (company/target/owner/status/date) has values that can be changed. (Met - status filter)

## Smoke Checks

| # | Check | Steps | Expected | Result | Evidence |
|---|-------|-------|----------|--------|----------|
| 1 | Previous disabled at offset 0; works from later page | Open report, set Page Size to 1, run report. Observe Previous at offset 0. Click Next to go to later page. Click Previous. | At offset 0, Previous is disabled (not clickable). On a later page, Previous is enabled and returns to previous page (offset decreases by limit). | PASS | Evidence: `docs/evidence/b2_4_3_2_4/js_01_initial.png` (offset 0, Previous disabled=True, Next disabled=False). `docs/evidence/b2_4_3_2_4/js_01b_after_next.png` (offset 1, Previous disabled=False, Next disabled=False). `docs/evidence/b2_4_3_2_4/js_01c_after_prev.png` (back at offset 0, Previous disabled=True). |
| 2 | Next enabled on truncated page; disabled on final page | On a truncated page (more records exist), observe Next. Navigate forward until final page (no more records). | Next is enabled when page is truncated (more records available). Next is disabled on final/non-truncated page and does not advance into empty results. | PASS | Evidence: `docs/evidence/b2_4_3_2_4/smoke_02_final.png` (final page after 13 Next clicks with 14 report-visible records at limit=1). Previous disabled=False, Next disabled=True. Truncated text ("Results truncated; use pagination to view more.") present on intermediate pages. |
| 3 | Filter change resets offset to 0 | Navigate to a later page (offset > 0). Change a non-pagination filter (status) and refresh/run. | Offset resets to 0 (first page) after filter change. | PASS | Evidence: `docs/evidence/b2_4_3_2_4/smoke_03_filter.png`. Before filter change: offset=3. Changed status filter to "Submitted", re-ran report. After filter change URL: status=Submitted&limit=1 (offset not in URL, defaults to 0). |
| 4 | Page Size change resets offset to 0 | Navigate to a later page (offset > 0). Change Page Size (limit) and refresh/run. | Offset resets to 0 (first page) after page size change. | PASS | Evidence: `docs/evidence/b2_4_3_2_4/smoke_04_pagesize.png`. Before page size change: offset=3. Changed limit from 1 to 2, re-ran report. After page size change URL: limit=2 (offset not in URL, defaults to 0). |

## Screenshot-to-Check Mapping

All screenshots are preserved in `docs/evidence/b2_4_3_2_4/`:

- **js_01_initial.png:** Check 1 at offset 0 (Previous disabled=True, Next disabled=False)
- **js_01b_after_next.png:** Check 1 after Next click (offset 1, Previous disabled=False, Next disabled=False)
- **js_01c_after_prev.png:** Check 1 after Previous click (back at offset 0, Previous disabled=True)
- **smoke_02_final.png:** Check 2 final page (Previous disabled=False, Next disabled=True, after 13 Next clicks)
- **smoke_03_filter.png:** Check 3 after status filter change (offset reset to 0)
- **smoke_04_pagesize.png:** Check 4 after page size change (offset reset to 0)

## Notes
- Browser: Chromium (headless, via Playwright 1.66.1)
- Page Size used: 1 (limit=1) for checks 1-3, changed to 2 for check 4
- Total stored records: 36 Snapshot records in database
- Report-visible records: 14 (filtered to authorized Performance Targets)
- Pages at limit=1: 14 (offsets 0-13)
- Truncation indicator: Present ("Results truncated; use pagination to view more.") on intermediate pages
- Console errors: 404s for some assets but report rendered correctly
- All 4 checks executed via automated Playwright browser automation with JavaScript-based interaction (native `disabled` property on `<a data-label="Previous/Next">` elements)

## Acceptance Gate
All 4 checks PASS with recorded evidence preserved in `docs/evidence/b2_4_3_2_4/`. B2.4.3.2.4 is now eligible for formal acceptance. B2.4.4.1 remains unauthorized until formal acceptance is granted.