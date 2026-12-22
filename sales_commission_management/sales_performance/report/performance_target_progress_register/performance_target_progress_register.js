// Copyright (c) 2026, LogiSoft and contributors
// For license information, please see license.txt

frappe.query_reports["Performance Target Progress Register"] = {
	filters: [
		{fieldname: "company", label: __("Company"), fieldtype: "Link", options: "Company"},
		{fieldname: "performance_target", label: __("Performance Target"), fieldtype: "Link", options: "Performance Target"},
		{fieldname: "target_owner", label: __("Target Owner"), fieldtype: "Data"},
		{fieldname: "source_document", label: __("Source Document (Sales Invoice)"), fieldtype: "Link", options: "Sales Invoice"},
		{fieldname: "item_code", label: __("Item Code"), fieldtype: "Link", options: "Item"},
		{fieldname: "from_date", label: __("From Date"), fieldtype: "Date"},
		{fieldname: "to_date", label: __("To Date"), fieldtype: "Date"},
		{fieldname: "event_type", label: __("Event Type"), fieldtype: "Select", options: "\nCredit\nReversal\nAdjustment"},
		{fieldname: "calculation_status", label: __("Calculation Status"), fieldtype: "Select", options: "\nComplete\nIncomplete\nError"}
	],
};
