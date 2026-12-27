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
        // Reset pagination to first page when any non-pagination filter changes
        var pagination_fields = ["limit", "offset"];
        report.filters.forEach(function (f) {
            var orig_onchange = f.df.onchange;
            f.df.onchange = function () {
                if (pagination_fields.indexOf(f.df.fieldname) === -1) {
                    report.set_filter_value("offset", 0);
                }
                if (orig_onchange) {
                    orig_onchange.apply(this, arguments);
                }
            };
        });

        // Add Previous / Next navigation buttons
        report.page.add_inner_button(__("Previous"), function () {
            var offset = report.get_filter_value("offset") || 0;
            var limit = report.get_filter_value("limit") || 1000;
            if (offset > 0) {
                var new_offset = Math.max(0, offset - limit);
                report.set_filter_value("offset", new_offset);
                report.refresh();
            }
        }, __("Pagination"));

        report.page.add_inner_button(__("Next"), function () {
            var offset = report.get_filter_value("offset") || 0;
            var limit = report.get_filter_value("limit") || 1000;
            // Check if there are more records (truncation indicator)
            var new_offset = offset + limit;
            report.set_filter_value("offset", new_offset);
            report.refresh();
        }, __("Pagination"));

        // Disable Previous on first page
        report.page.fields_dict.offset && report.page.fields_dict.offset.$input.on("change", function () {
            update_pagination_buttons(report);
        });
        update_pagination_buttons(report);
    },

    after_refresh: function (report) {
        update_pagination_buttons(report);
    }
};

function update_pagination_buttons(report) {
    var offset = report.get_filter_value("offset") || 0;
    var prev_btn = report.page.inner_buttons && report.page.inner_buttons["Previous"];
    if (prev_btn) {
        if (offset <= 0) {
            prev_btn.prop("disabled", true);
        } else {
            prev_btn.prop("disabled", false);
        }
    }
}
