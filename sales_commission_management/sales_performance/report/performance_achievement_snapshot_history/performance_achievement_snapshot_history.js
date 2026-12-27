// Copyright (c) 2026, LogiSoft and contributors
// For license information, please see license.txt

frappe.query_reports["Performance Achievement Snapshot History"] = {
    filters: [
        {fieldname: "company", label: __("Company"), fieldtype: "Link", options: "Company"},
        {fieldname: "performance_target", label: __("Performance Target"), fieldtype: "Link", options: "Performance Target"},
        {fieldname: "target_owner", label: __("Target Owner"), fieldtype: "Data"},
        {fieldname: "status", label: __("Status"), fieldtype: "Select", options: "\nDraft\nSubmitted\nCancelled"},
        {fieldname: "from_date", label: __("From Date"), fieldtype: "Date"},
        {fieldname: "to_date", label: __("To Date"), fieldtype: "Date"},
        {fieldname: "limit", label: __("Page Size"), fieldtype: "Int", default: 1000},
        {fieldname: "offset", label: __("Offset"), fieldtype: "Int", default: 0}
    ],

    onload: function (report) {
        var pagination_fields = ["limit", "offset"];

        // Reset offset when any non-pagination filter changes.
        // Also reset offset when page size (limit) changes.
        report.filters.forEach(function (f) {
            var orig_onchange = f.df.onchange;
            f.df.onchange = function () {
                if (f.df.fieldname === "limit") {
                    report.set_filter_value("offset", 0);
                } else if (pagination_fields.indexOf(f.df.fieldname) === -1) {
                    report.set_filter_value("offset", 0);
                }
                if (orig_onchange) {
                    orig_onchange.apply(this, arguments);
                }
            };
        });

        // Capture summary data from render_summary (Frappe does not assign report_summary).
        var original_render_summary = report.render_summary;
        report._summary_captured = false;
        report.render_summary = function (summary) {
            report._last_summary = summary || [];
            report._summary_captured = true;
            if (original_render_summary) {
                original_render_summary.apply(this, arguments);
            }
        };

        // Retain handles returned by add_inner_button
        var prev_btn = report.page.add_inner_button(__("Previous"), function () {
            var offset = report.get_filter_value("offset") || 0;
            var limit = report.get_filter_value("limit") || 1000;
            if (offset > 0) {
                var new_offset = Math.max(0, offset - limit);
                report.set_filter_value("offset", new_offset);
                report.refresh();
            }
        }, __("Pagination"));

        var next_btn = report.page.add_inner_button(__("Next"), function () {
            var offset = report.get_filter_value("offset") || 0;
            var limit = report.get_filter_value("limit") || 1000;
            // Only advance if more records are available (truncation)
            if (report._has_more) {
                var new_offset = offset + limit;
                report.set_filter_value("offset", new_offset);
                report.refresh();
            }
        }, __("Pagination"));

        // Store handles for later state updates
        report._prev_btn = prev_btn;
        report._next_btn = next_btn;
        report._has_more = false;

        update_pagination_state(report);
    },

    after_refresh: function (report) {
        // Determine if there are more records from the captured summary.
        // Use the summary value (boolean) as a stable machine-readable marker.
        var truncated = false;
        if (report._summary_captured) {
            (report._last_summary || []).forEach(function (s) {
                if (s && (s.value === true || s.value === 1)) {
                    truncated = true;
                }
            });
        }
        report._summary_captured = false;
        report._has_more = truncated;
        update_pagination_state(report);
    }
};

function update_pagination_state(report) {
    var offset = report.get_filter_value("offset") || 0;
    // Previous disabled on first page
    if (report._prev_btn) {
        if (offset <= 0) {
            report._prev_btn.prop("disabled", true).addClass("disabled");
        } else {
            report._prev_btn.prop("disabled", false).removeClass("disabled");
        }
    }
    // Next disabled when no more records
    if (report._next_btn) {
        if (report._has_more) {
            report._next_btn.prop("disabled", false).removeClass("disabled");
        } else {
            report._next_btn.prop("disabled", true).addClass("disabled");
        }
    }
}
