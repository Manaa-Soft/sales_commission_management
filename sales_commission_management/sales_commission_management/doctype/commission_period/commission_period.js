frappe.ui.form.on("Commission Period", {
	refresh(frm) {
		if (frm.is_new() || frm.doc.status !== "Closed") return;
		const roles = ["System Manager", "Commission Manager", "Accounts Manager"];
		if (!roles.some((role) => frappe.user.has_role(role))) return;
		frm.add_custom_button(__("Reopen Period"), () => {
			frappe.prompt(
				[
					{
						fieldname: "reason",
						fieldtype: "Small Text",
						label: __("Reason"),
						reqd: 1,
					},
				],
				(values) => {
					frappe.call({
						method: "sales_commission_management.sales_commission_management.doctype.commission_period.commission_period.reopen_commission_period",
						args: { docname: frm.doc.name, reason: values.reason },
						freeze: true,
						freeze_message: __("Reopening period..."),
						callback: () => frm.reload_doc(),
					});
				},
				__("Reopen Commission Period"),
				__("Reopen")
			);
		});
	},
});
