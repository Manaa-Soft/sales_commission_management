frappe.provide("frappe.dashboards.chart_sources");

frappe.dashboards.chart_sources["Performance Coverage Status"] = {
	method: "sales_commission_management.sales_performance.performance_dashboard.chart_coverage_status",
	filters: [
		{
			fieldname: "company",
			label: __("Company"),
			fieldtype: "Link",
			options: "Company",
		},
	],
};