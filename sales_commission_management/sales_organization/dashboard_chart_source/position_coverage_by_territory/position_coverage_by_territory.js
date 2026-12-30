frappe.provide("frappe.dashboards.chart_sources");

frappe.dashboards.chart_sources["Position Coverage by Territory"] = {
	method: "sales_commission_management.sales_commission_management.organization_dashboard.chart_position_coverage_by_territory",
	filters: [
		{
			fieldname: "company",
			label: __("Company"),
			fieldtype: "Link",
			options: "Company",
		},
	],
};