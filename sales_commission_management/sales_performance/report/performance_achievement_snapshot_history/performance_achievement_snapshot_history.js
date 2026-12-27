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
};
