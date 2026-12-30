frappe.provide("frappe.dashboards.chart_sources");

frappe.dashboards.chart_sources["Attribution Coverage"] = {
	method: "sales_commission_management.sales_commission_management.credit_governance_dashboard.chart_attribution_coverage",
	filters: [
		{
			fieldname: "company",
			label: __("Company"),
			fieldtype: "Link",
			options: "Company",
		},
	],
};