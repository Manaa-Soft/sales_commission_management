frappe.provide("frappe.dashboards.chart_sources");

frappe.dashboards.chart_sources["GL Reconciliation Status"] = {
	method: "sales_commission_management.sales_commission_management.credit_governance_dashboard.chart_gl_reconciliation_status",
	filters: [
		{
			fieldname: "company",
			label: __("Company"),
			fieldtype: "Link",
			options: "Company",
		},
	],
};