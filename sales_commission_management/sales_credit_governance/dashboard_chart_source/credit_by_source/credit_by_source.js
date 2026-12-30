frappe.provide("frappe.dashboards.chart_sources");

frappe.dashboards.chart_sources["Credit by Source"] = {
	method: "sales_commission_management.sales_commission_management.credit_governance_dashboard.chart_credit_by_source",
	filters: [
		{
			fieldname: "company",
			label: __("Company"),
			fieldtype: "Link",
			options: "Company",
		},
	],
};