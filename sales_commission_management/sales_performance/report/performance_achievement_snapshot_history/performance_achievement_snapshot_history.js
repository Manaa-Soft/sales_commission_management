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
    }
};
